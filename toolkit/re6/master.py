"""RE6 target package discovery and master access helpers.

Two master inputs are supported:

* a third-party RE6 MOD zip (or unpacked copy), used as-is for supports/menu; and
* a retail ARC directory (for example a pristine ``backup_before_RC1`` directory or
  the game's read-only ``nativePC/arc/DX9``), from which the requested character's
  body / menu / support / texture arcs are selected automatically.

Nothing here hard-codes a single body bone count, material hash or hand texture name:
body skeletons, active materials, texture bindings and hand templates are all read
from the actual target ``.mod`` / ``.mrl`` data.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from collections import defaultdict
from pathlib import Path

from .re6core import load_core

# Game-wide character slot metadata (logical retail slot layout, not model data).
RE6_TARGET_SPECS = {
    "leon": dict(slot=0, friendly="Leon", variants=["Usa", "Asia"], menu="MenuLeon", extras=[]),
    "helena": dict(slot=1, friendly="Helena", variants=["Usa", "Asia"], menu="MenuLeon", extras=[]),
    "chris": dict(slot=2, friendly="Chris", variants=["Asia", "Bad", "Europe"], menu="MenuChris",
                 extras=["e1215.arc", "e2000.arc", "e2220.arc", "e2310.arc"]),
    "piers": dict(slot=3, friendly="Piers", variants=["Asia", "Canon", "Europe", "Personal"], menu="MenuChris", extras=[]),
    "jake": dict(slot=4, friendly="Jake", variants=["Asia", "Europe", "Monitor", "Snow"], menu="MenuJake", extras=[]),
    "sherry": dict(slot=5, friendly="Sherry", variants=["Asia", "Europe", "Monitor", "Snow"], menu="MenuJake", extras=[]),
    "ada": dict(slot=6, friendly="Ada", variants=["A"], menu="MenuAda", extras=[]),
    "agent": dict(slot=7, friendly="Helper", variants=["Normal"], menu=None, extras=[]),
}
TARGET_ALIASES = {
    "里昂": "leon", "海伦娜": "helena", "克里斯": "chris", "皮尔斯": "piers",
    "杰克": "jake", "雪莉": "sherry", "雪梨": "sherry", "艾达": "ada", "特工": "agent",
    "pl00": "leon", "pl01": "helena", "pl02": "chris", "pl03": "piers",
    "pl04": "jake", "pl05": "sherry", "pl06": "ada", "pl07": "agent",
    "upl00": "leon", "upl01": "helena", "upl02": "chris", "upl03": "piers",
    "upl04": "jake", "upl05": "sherry", "upl06": "ada", "upl07": "agent",
}


def normalize_target(target):
    key = str(target or "").strip().lower()
    return TARGET_ALIASES.get(key, key)


def target_spec(target):
    return RE6_TARGET_SPECS.get(normalize_target(target))


def _resolve_arc_dir(master_path):
    p = Path(master_path)
    if p.is_dir():
        if any(p.glob("*.arc")):
            return p
        for cand in (p / "nativePC" / "arc" / "DX9", p / "arc" / "DX9"):
            if cand.is_dir():
                return cand
        # last resort: first directory containing ARC files
        hits = list(p.rglob("*.arc"))
        if hits:
            return hits[0].parent
    return None


def _stock_selection(arc_dir, target):
    """Select the canonical retail arc set for `target` from a full game/backup directory."""
    spec = target_spec(target)
    if not spec:
        return None
    slot = spec["slot"]
    files = {p.name.lower(): p for p in Path(arc_dir).glob("*.arc") if p.is_file()}
    warning = None
    selected = set()
    if normalize_target(target) == "agent":
        names = ["uPl07HelperNormal.arc", "uPl07HeadHelper.arc", "uPl07HandLeftHelper.arc",
                 "uPl07HandRightHelper.arc", "uPl07AcHeadHelper.arc"]
        selected.update(n for n in names if n.lower() in files)
        return selected, warning
    for variant in spec["variants"]:
        body = f"uPl{slot:02d}{spec['friendly']}{variant}.arc".lower()
        if body in files:
            selected.add(body)
        for part in ("Head", "AcHead", "HandLeft", "HandRight"):
            sup = f"uPl{slot:02d}{part}{spec['friendly']}{variant}.arc".lower()
            if sup in files:
                selected.add(sup)
            else:
                # Some characters use one variant only for supports, or a shorter alias.
                alt = f"uPl{slot:02d}{part}{spec['friendly']}.arc".lower()
                if alt in files:
                    selected.add(alt)
    if spec.get("menu"):
        menu_name = spec["menu"].lower()
        if not menu_name.endswith(".arc"):
            menu_name += ".arc"
        if menu_name in files:
            selected.add(menu_name)
    tex_re = re.compile(rf"^upltex0{slot}[0-9a-f]{{2}}_\d+\.arc$", re.I)
    for low in files:
        if tex_re.match(low):
            selected.add(low)
    for ex in spec.get("extras", []):
        if ex.lower() in files:
            selected.add(ex.lower())
    return selected, warning


def extract_master_arcs(master_path, out_dir, target=None):
    """Extract/copy every target `.arc` into out_dir; returns {name: path}.

    For a directory input, if it is a complete game/backup directory the canonical
    character arc set is selected using ``target``.  A small curated directory (or a
    directory that does not match the retail naming) is copied as-is.
    """
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    master_path = Path(master_path)
    arcs = {}
    if master_path.is_dir():
        arc_dir = _resolve_arc_dir(master_path)
        if arc_dir is None:
            raise RuntimeError(f"no .arc files found in master directory {master_path}")
        files = {p.name.lower(): p for p in arc_dir.glob("*.arc") if p.is_file()}
        selected = None
        if target:
            selected, _ = _stock_selection(arc_dir, target)
            if selected:
                # If this looks like a curated directory already reduced to the target,
                # still use the selection (it will contain the same files).
                pass
        if not selected:
            # curated / unknown naming directory: take every top-level ARC
            selected = set(files)
        if len(selected & set(files)) == 0 and len(files) <= 64:
            selected = set(files)
        for low in sorted(selected):
            p = files.get(low)
            if p is None:
                continue
            dst = out / p.name
            if not dst.exists() or dst.stat().st_size != p.stat().st_size:
                shutil.copyfile(p, dst)
            arcs[dst.name] = dst
    else:
        with zipfile.ZipFile(master_path) as z:
            for n in z.namelist():
                if n.lower().endswith(".arc"):
                    name = Path(n).name
                    dst = out / name
                    dst.write_bytes(z.read(n))
                    arcs[dst.name] = dst
    if not arcs:
        raise RuntimeError(f"no .arc entries found in master {master_path}")
    return dict(sorted(arcs.items()))


def arc_entries(path):
    core = load_core()
    return core["arc"].read_table(path)


def read_entry(arc_path, tail=None):
    """Read the entry whose name ends with `tail` (or the sole .mod if tail is None)."""
    core = load_core(); arc = core["arc"]
    rows = arc.read_table(arc_path)
    matches = []
    for row in rows:
        name, rest = row[0], row[1:]
        if tail is None:
            matches.append((name, rest))
        elif name.lower().endswith("/" + tail.lower()) or name.lower() == tail.lower():
            matches.append((name, rest))
    if len(matches) != 1:
        raise RuntimeError(f"{arc_path}: expected 1 entry matching {tail!r}, found {len(matches)}")
    name, rest = matches[0]
    return name, arc.read_entry(arc_path, *rest)


def arc_names(arc_path):
    return [r[0] for r in arc_entries(arc_path)]


# --------------------------------------------------------------------------- generic discovery
def _basename_tex(path_text):
    return Path(str(path_text).replace("\\", "/")).name.lower() + ".tex"


def _arc_class(name):
    low = name.lower()
    if low.startswith("menu"):
        return "menu"
    if "handleft" in low:
        return "handL"
    if "handright" in low:
        return "handR"
    if "achead" in low or "head" in low:
        return "support"
    if low.startswith("upltex"):
        return "texture"
    return "body"


def _variant_of_arc(name, spec):
    low = name.lower()
    if spec:
        for v in spec["variants"]:
            if low.endswith(v.lower() + ".arc"):
                return v.lower()
    m = re.match(r"^upl\d{2}.+?([a-z][a-z0-9]*)\.arc$", low)
    return m.group(1) if m else None


def _finger_fn_ids():
    from .bind import HAND_FN_CHAINS
    return {fn for side in HAND_FN_CHAINS.values()
            for k, fns in side.items() if k != "root" for fn in fns}


def choose_finger_routing(fn_ids, has_separate_hands):
    """Three-tier finger routing decision from the target skeleton's actual fn ids."""
    if len(set(int(x) for x in fn_ids) & _finger_fn_ids()) >= 8:
        return "body_fingers"
    if has_separate_hands:
        return "separate_17bone_hands"
    return "wrist_fold"


def _mod_material_skin_score(mod, doc, core):
    """Fraction of a material's vertex weight attached to skin/hand/head bones."""
    fn_ids = [b[0] for b in mod.bone_table()]
    finger = _finger_fn_ids()
    skin_fns = {3, 4, 8, 13} | finger
    totals = defaultdict(float); skin = defaultdict(float)
    for i in range(len(mod.meshes)):
        mesh = mod.meshes[i]
        mi = (mesh.flags >> 12) | (mesh.unk6 << 4)
        d = core["mod211"].decode_vertices(mod, i)
        ids, w = d["ids"], d["w"]
        if ids is None or w is None:
            continue
        for k in range(ids.shape[1]):
            for j in range(len(ids)):
                ww = float(w[j, k])
                if ww <= 0:
                    continue
                fid = fn_ids[int(ids[j, k])]
                totals[mi] += ww
                if fid in skin_fns:
                    skin[mi] += ww
    return {mi: skin[mi] / totals[mi] if totals[mi] > 0 else 0.0 for mi in range(len(doc.materials))}


def _role_record(rec, active_hash, tex_set):
    """Extract texture basenames for one material hash from one MRL record."""
    entry = rec["by_mat"].get(active_hash)
    if not entry:
        return None
    # Only the primary albedo/normal/mask binding is the atlas slot; secondary
    # albedos (e.g. the shared pl_blood_BM damage overlay) must stay untouched.
    alb = [n for n in entry["albedo"][:1] if n in tex_set]
    nrm = [n for n in entry["normal"][:1] if n in tex_set]
    msk = [n for n in entry["mask"][:1] if n in tex_set]
    if not alb:
        return None
    return dict(arc=rec["arc"], path=rec["path"], albedo=alb, normal=nrm, mask=msk)


def _pick_active_material(mod, doc, mat_roles, tex_set, relevant_arcs, core):
    scores = _mod_material_skin_score(mod, doc, core)
    # material vertex mass (for tie-breaks)
    mass = defaultdict(int)
    for i, mesh in enumerate(mod.meshes):
        mi = (mesh.flags >> 12) | (mesh.unk6 << 4)
        mass[mi] += int(mesh.vertexCount)
    best = None
    for mi, mat_hash in enumerate(doc.materials):
        if mat_hash not in mat_roles:
            continue
        recs = [r for r in mat_roles[mat_hash] if r["arc"] in relevant_arcs]
        role_recs = [x for x in (_role_record(r, mat_hash, tex_set) for r in recs) if x]
        if not role_recs:
            # allow a record from outside the narrow set (e.g. variant shared MRL)
            recs = mat_roles[mat_hash]
            role_recs = [x for x in (_role_record(r, mat_hash, tex_set) for r in recs) if x]
        if not role_recs:
            continue
        has_nm = any(x["normal"] for x in role_recs)
        score = (1 if has_nm else 0, len(role_recs), round(float(scores.get(mi, 0.0)), 4), mass.get(mi, 0))
        if best is None or score > best[0]:
            best = (score, mat_hash, role_recs)
    if best is None:
        raise RuntimeError("could not detect an active body material with a bound albedo texture in target MRLs")
    return int(best[1]), best[2]


def record_matches_body_group(group, rec, texture_arcs):
    """True when an MRL record is a body MRL for this skeleton group.

    Inside a body ARC only the exact body-mod MRL (``pl0500.mrl``) counts; other MRLs
    in the same ARC belong to face/hand helpers.  Inside texture ARCs the body texture
    MRLs (``pl0500_0.mrl`` / ``pl0010_0.mrl``) match by stem prefix.
    """
    member_arcs = {m["arc"] for m in group["members"]}
    stems = {Path(m["mod_name"]).stem.lower() for m in group["members"]}
    mrl_stem = Path(rec["path"]).stem.lower()
    if rec["arc"] in member_arcs:
        return mrl_stem in stems
    if rec["arc"] in set(texture_arcs):
        arc_stem = Path(rec["arc"]).stem.lower()
        expected = ("pl" + arc_stem[6:]) if arc_stem.startswith("upltex") else None
        if not expected:
            return False
        if not (mrl_stem == expected or mrl_stem.startswith(expected + "_")):
            return False
        return any(mrl_stem == s or mrl_stem.startswith(s + "_") for s in stems)
    return False


def _collect_body_texture_names(group, mat_roles, tex_set, texture_arcs):
    active = group["active_mat_hash"]
    alb, nrm, msk = set(), set(), set()
    for rec in mat_roles.get(active, []):
        if not record_matches_body_group(group, rec, texture_arcs):
            continue
        rr = _role_record(rec, active, tex_set)
        if not rr:
            continue
        alb.update(rr["albedo"]); nrm.update(rr["normal"]); msk.update(rr["mask"])
    if not alb:
        # fallback: any record whose MRL stem starts with a body mod stem, else all
        for rec in mat_roles.get(active, []):
            rr = _role_record(rec, active, tex_set)
            if rr:
                alb.update(rr["albedo"]); nrm.update(rr["normal"]); msk.update(rr["mask"])
    group["body_albedo_names"] = sorted(alb)
    group["body_normal_names"] = sorted(nrm)
    group["body_mask_names"] = sorted(msk)


def _hand_template_candidate(arc_name, side, arc_contents, mat_roles, tex_set, active_mat_hash=None, core=None):
    """Describe the 17-bone hand template in one hand ARC, choosing the hand material."""
    core = core or load_core()
    mod211, model = core["mod211"], core["model"]
    mods = [(p, b) for p, b in arc_contents[arc_name] if p.lower().endswith(".mod")]
    mods = [(p, b) for p, b in mods if mod211.Mod211.parse(b).boneCount == 17]
    if len(mods) != 1:
        return None
    mod_path, mod_blob = mods[0]
    m = mod211.Mod211.parse(mod_blob)
    doc = model.from_mod(m)
    fn_fingers = _finger_fn_ids()
    fns = {b[0] for b in m.bone_table()}
    if side == "L":
        expected_root = 13
    else:
        expected_root = 8
    if expected_root not in fns or not (fns & fn_fingers):
        return None
    # material choice: prefer the body group's active material when present; otherwise
    # prefer the hand material with MRL roles and greatest vertex usage.
    by_mat_count = defaultdict(int)
    for part in doc.parts:
        by_mat_count[doc.materials[part.material]] += len(part.pos)
    cand_hashes = [h for h in set(doc.materials) if h in mat_roles and any(
        _role_record(r, h, tex_set) for r in mat_roles[h])]
    if not cand_hashes:
        return None
    if active_mat_hash in cand_hashes:
        chosen = int(active_mat_hash)
    else:
        chosen = max(cand_hashes, key=lambda h: (by_mat_count.get(h, 0), h))
    # role records: prefer MRLs belonging to this hand arc, then the hand-mod MRLs in
    # texture arcs (matching plNNNx_0.mrl), then any record with valid textures.
    local_tex = {Path(p).name.lower() for p, _ in arc_contents[arc_name] if p.lower().endswith(".tex")}
    stem = Path(mod_path).stem.lower()
    recs = []
    for rec in mat_roles.get(chosen, []):
        rr = _role_record(rec, chosen, tex_set)
        if not rr:
            continue
        rr["local"] = any(n in local_tex for n in rr["albedo"])
        rr["hand_mrl"] = rec["arc"] == arc_name.lower() or Path(rec["path"]).name.lower().startswith(stem)
        recs.append(rr)
    if not recs:
        return None
    recs.sort(key=lambda r: (not r["local"], not r["hand_mrl"], r["arc"]))
    chosen_rec = recs[0]
    # If a local record has albedo but no normal, merge normal names from another record.
    alb = list(chosen_rec["albedo"])
    nrm = list(chosen_rec["normal"])
    if not nrm:
        for rr in recs:
            if rr["normal"]:
                nrm = list(rr["normal"]); break
    bm_name = alb[0]
    nm_name = nrm[0] if nrm else None
    return dict(
        side=side, arc_name=arc_name.lower(), arc_display=arc_name,
        mod_name=mod_path, mod_blob=mod_blob, bone_count=17,
        material_hash=int(chosen), bm_name=bm_name, nm_name=nm_name,
        local_tex=local_tex, has_local_bm=bool(bm_name in local_tex),
    )


def discover_target_package(arcs, target):
    """Inspect target arcs and return skeleton groups, hand templates and support lists."""
    core = load_core()
    spec = target_spec(target)
    target_n = normalize_target(target)
    slot = spec["slot"] if spec else None
    arc_contents = {}
    tex_set = set()
    tex_blobs = {}
    for name, path in sorted(arcs.items()):
        rows = core["arc"].read_table(path)
        entries = []
        for row in rows:
            blob = core["arc"].read_entry(path, *row[1:])
            entries.append((row[0], blob))
            if row[0].lower().endswith(".tex"):
                bn = Path(row[0]).name.lower()
                tex_set.add(bn)
                tex_blobs.setdefault(bn, blob)
        arc_contents[name] = entries
    arc_class = {name: _arc_class(name) for name in arcs}
    texture_arcs = {name for name, c in arc_class.items() if c == "texture"}
    body_arc_names = {name for name, c in arc_class.items() if c == "body"}
    menu_arc_names = {name for name, c in arc_class.items() if c == "menu"}
    hand_arc_names = {"L": sorted(n for n, c in arc_class.items() if c == "handL"),
                      "R": sorted(n for n, c in arc_class.items() if c == "handR")}

    # ---- parse MRLs and build material-role table
    mrl_records = []
    mat_roles = defaultdict(list)
    for arc_name, entries in arc_contents.items():
        for vpath, blob in entries:
            if not vpath.lower().endswith(".mrl"):
                continue
            try:
                ma = core["mrl"].parse(blob)
            except Exception:
                continue
            if not ma.materials:
                continue
            by_mat = {}
            for mat in ma.materials:
                roles = core["mrl"].roles(ma, mat)
                alb = [_basename_tex(x) for x in roles.get("albedo", [])]
                nrm = [_basename_tex(x) for x in roles.get("normal", [])]
                msk = [_basename_tex(x) for x in roles.get("mask", [])]
                by_mat[int(mat.name)] = dict(albedo=alb, normal=nrm, mask=msk)
            rec = dict(arc=arc_name, path=vpath, blob=blob, by_mat=by_mat)
            mrl_records.append(rec)
            for h, info in by_mat.items():
                mat_roles[h].append(rec)

    # ---- body candidates
    chara_dir_re = re.compile(
        r"^data/chara/pl/pl0(\d)00/model/pl(\d{3})0\.mod$", re.I)
    body_candidates = []
    all_body_mod_keys = set()
    for arc_name, entries in arc_contents.items():
        if arc_name not in body_arc_names and arc_name not in menu_arc_names:
            continue
        for vpath, blob in entries:
            vp = vpath.replace("\\", "/").lower()
            if not vp.endswith(".mod"):
                continue
            m = chara_dir_re.match(vp)
            if not m:
                continue
            if slot is not None and int(m.group(1)) != int(slot):
                continue
            mm = core["mod211"].Mod211.parse(blob)
            if mm.boneCount < 24:
                continue
            fns = {b[0] for b in mm.bone_table()}
            if not {0, 1, 2, 3, 4, 8, 13, 15, 16, 20}.issubset(fns):
                continue
            body_candidates.append((arc_name, vpath, blob, mm))
            all_body_mod_keys.add((arc_name, vpath))
    if not body_candidates:
        raise RuntimeError(f"no target body .mod found for target={target_n!r} in master arcs")

    # ---- hand templates available? (before hand_mode decision)
    def best_hand_candidate_for_any(side, active_hash=None):
        for cand in hand_arc_names[side]:
            info = _hand_template_candidate(cand, side, arc_contents, mat_roles, tex_set,
                                            active_mat_hash=active_hash, core=core)
            if info:
                return info
        return None
    probe_hands = {s: best_hand_candidate_for_any(s) for s in ("L", "R")}
    finger_fn = _finger_fn_ids()
    has_separate_hands = all(probe_hands[s] is not None for s in ("L", "R"))

    # ---- parse each body candidate and choose active material / hand mode
    candidates = []
    for arc_name, vpath, blob, mm in body_candidates:
        doc = core["model"].from_mod(mm)
        fns = sorted({b[0] for b in mm.bone_table()})
        relevant = ({arc_name} if arc_name not in menu_arc_names else set()) | texture_arcs
        active_hash, role_recs = _pick_active_material(mm, doc, mat_roles, tex_set, relevant, core)
        hand_mode = choose_finger_routing(fns, has_separate_hands)
        sig = (int(mm.boneCount), tuple(fns), int(active_hash), hand_mode)
        candidates.append(dict(arc=arc_name, path=vpath, blob=blob, mod=mm, doc=doc,
                               fns=fns, active_mat_hash=int(active_hash), role_recs=role_recs,
                               hand_mode=hand_mode, signature=sig,
                               bone_count=int(mm.boneCount),
                               is_menu=arc_name in menu_arc_names,
                               variant=_variant_of_arc(arc_name, spec)))

    # ---- group by skeleton signature
    groups_by_sig = {}
    for cand in candidates:
        sig = cand["signature"]
        g = groups_by_sig.get(sig)
        if g is None:
            g = dict(
                signature=sig, bone_count=cand["bone_count"], fn_ids=list(sig[1]),
                active_mat_hash=cand["active_mat_hash"], hand_mode=cand["hand_mode"],
                members=[], variants=[], representative=None,
            )
            groups_by_sig[sig] = g
        g["members"].append(dict(arc=cand["arc"], arc_path=str(arcs[cand["arc"]]),
                                 mod_name=cand["path"], blob=cand["blob"],
                                 is_menu=cand["is_menu"], variant=cand["variant"]))
        if cand["variant"] and cand["variant"] not in g["variants"]:
            g["variants"].append(cand["variant"])
        if g["representative"] is None or (g["representative"]["is_menu"] and not cand["is_menu"]):
            g["representative"] = dict(arc=cand["arc"], mod_name=cand["path"], blob=cand["blob"],
                                       is_menu=cand["is_menu"])
    groups = list(groups_by_sig.values())
    for g in groups:
        _collect_body_texture_names(g, mat_roles, tex_set, texture_arcs)
        g["signature_json"] = [g["bone_count"], list(g["fn_ids"]), g["active_mat_hash"], g["hand_mode"]]
        # hand templates for this group
        g["hand_templates"] = {}
        if g["hand_mode"] == "separate_17bone_hands":
            variant_set = {v.lower() for v in g["variants"]}
            for side in ("L", "R"):
                mapped = []
                for cand in hand_arc_names[side]:
                    hv = _variant_of_arc(cand, spec)
                    if hv in variant_set or (len(groups) == 1):
                        info = _hand_template_candidate(cand, side, arc_contents, mat_roles, tex_set,
                                                        active_mat_hash=g["active_mat_hash"], core=core)
                        if info:
                            info["variant"] = hv
                            mapped.append(info)
                if not mapped:
                    # fallback: any valid hand template (used when menu-only skeleton groups exist)
                    info = best_hand_candidate_for_any(side, active_hash=g["active_mat_hash"])
                    if info:
                        mapped.append(info)
                if not mapped:
                    raise RuntimeError(f"hand_mode=separate_17bone_hands but no 17-bone hand template for side {side}")
                # prefer local textures, then Europe/Asia/Monitor/Snow
                def rank(info):
                    low = info["arc_name"]
                    order = ["europe", "asia", "monitor", "snow"]
                    ri = next((i for i, tok in enumerate(order) if tok in low), len(order))
                    return (0 if info["has_local_bm"] else 1, ri, low)
                mapped.sort(key=rank)
                g["hand_templates"][side] = mapped[0]

    # ---- assign each hand arc to a group (by variant token; fallback single group)
    hand_arc_group = {"L": {}, "R": {}}
    for side in ("L", "R"):
        for cand in hand_arc_names[side]:
            hv = _variant_of_arc(cand, spec)
            target_g = None
            for g in groups:
                if g["hand_mode"] != "separate_17bone_hands":
                    continue
                if hv and hv in {v.lower() for v in g["variants"]}:
                    target_g = g; break
            if target_g is None:
                sep = [g for g in groups if g["hand_mode"] == "separate_17bone_hands"]
                if len(sep) == 1:
                    target_g = sep[0]
                elif len(groups) == 1 and sep:
                    target_g = sep[0]
            if target_g is not None:
                hand_arc_group[side][cand] = target_g["signature"]
    for g in groups:
        g["hand_arcs"] = {
            side: sorted(arc for arc, sig in hand_arc_group[side].items() if sig == g["signature"])
            for side in ("L", "R")
        }

    # group-level body texture template names / support mods
    groups_json = []
    for idx, g in enumerate(groups):
        groups_json.append({
            "index": idx, "signature": g["signature_json"], "bone_count": g["bone_count"],
            "fn_ids": g["fn_ids"], "active_mat_hash": g["active_mat_hash"],
            "hand_mode": g["hand_mode"], "variants": g["variants"],
            "members": [dict(arc=m["arc"], mod_name=m["mod_name"], is_menu=m["is_menu"],
                             variant=m["variant"]) for m in g["members"]],
            "body_albedo_names": g["body_albedo_names"],
            "body_normal_names": g["body_normal_names"],
            "hand_arcs": g["hand_arcs"],
            "hand_templates": {
                side: dict(arc=info["arc_display"], mod_name=info["mod_name"],
                           material_hash=info["material_hash"], bm_name=info["bm_name"],
                           nm_name=info["nm_name"], has_local_bm=info["has_local_bm"])
                for side, info in g["hand_templates"].items()
            },
        })

    # ---- target support mods (all non-body target-character mods in support/menu arcs)
    support_mods = []
    if slot is not None:
        target_prefixes = (f"data/chara/pl/pl0{slot}00/", f"data/event/face/pl0{slot}00/")
        for arc_name, entries in arc_contents.items():
            if (arc_name not in body_arc_names and arc_name not in menu_arc_names
                    and arc_class[arc_name] not in ("support", "handL", "handR")):
                continue
            for vpath, _ in entries:
                vp = vpath.replace("\\", "/").lower()
                if not vp.endswith(".mod") or (arc_name, vpath) in all_body_mod_keys:
                    continue
                if any(vp.startswith(pref) for pref in target_prefixes):
                    support_mods.append(dict(arc=arc_name, mod_name=vpath))

    # ---- global preferred hand entity (backward compatibility helper)
    hand_templates_legacy = {}
    for side in ("L", "R"):
        best = None
        for cand in hand_arc_names[side]:
            info = _hand_template_candidate(cand, side, arc_contents, mat_roles, tex_set, core=core)
            if info and (best is None or (info["has_local_bm"] and not best["has_local_bm"])):
                best = info
        if best:
            hand_templates_legacy[side] = {
                "arc_name": best["arc_display"], "arc_path": str(arcs[best["arc_display"]]),
                "mod_name": best["mod_name"], "mod_blob": best["mod_blob"],
                "mod211": core["mod211"].Mod211.parse(best["mod_blob"]),
                "material_hash": best["material_hash"], "bm_name": best["bm_name"],
                "nm_name": best["nm_name"],
            }

    discovery = dict(
        target=target_n, spec=spec, slot=slot,
        groups=groups, groups_json=groups_json,
        hand_arcs=hand_arc_names, hand_arc_group=hand_arc_group,
        hand_templates_legacy=hand_templates_legacy,
        support_mods=support_mods,
        arc_class=arc_class, texture_arcs=sorted(texture_arcs),
        arc_contents=arc_contents, mrl_records=mrl_records, mat_roles=dict(mat_roles),
        tex_set=sorted(tex_set), tex_blobs=tex_blobs,
    )
    return discovery


def discovery_summary(discovery):
    """JSON-safe minimal discovery summary for pipeline reports."""
    return dict(
        target=discovery["target"], slot=discovery["slot"],
        groups=discovery["groups_json"],
        hand_arcs=discovery["hand_arcs"],
        support_mod_count=len(discovery["support_mods"]),
        texture_arcs=discovery["texture_arcs"],
        arc_classes=discovery["arc_class"],
    )


# --------------------------------------------------------------------------- legacy helpers
def find_body_arc_and_mod(arcs, target=None):
    """Legacy wrapper: return (arc_name, arc_path, mod_member, mod_blob) of first body group."""
    if target is not None:
        d = discover_target_package(arcs, target)
        g = d["groups"][0]
        rep = g["representative"]
        return rep["arc"], str(arcs[rep["arc"]]), rep["mod_name"], rep["blob"]
    core = load_core(); mod211 = core["mod211"]
    for name, path in sorted(arcs.items()):
        low = name.lower()
        if "hand" in low or "tex" in low or low.startswith("menu"):
            continue
        try:
            rows = arc_entries(path)
        except Exception:
            continue
        for row in rows:
            nm = row[0]
            if not nm.lower().endswith(".mod"):
                continue
            try:
                blob = core["arc"].read_entry(path, *row[1:])
                m = mod211.Mod211.parse(blob)
            except Exception:
                continue
            if m.boneCount >= 24:
                return name, path, nm, blob
    raise RuntimeError("no body .mod found in master arcs")


def find_hand_templates(arcs, target=None):
    """Legacy wrapper: locate 17-bone hand templates (prefer local textures/Europe)."""
    if target is not None:
        d = discover_target_package(arcs, target)
        out = {}
        for side, rec in d["hand_templates_legacy"].items():
            out[side] = dict(arc_name=rec["arc_name"], arc_path=rec["arc_path"],
                             mod_name=rec["mod_name"], mod_blob=rec["mod_blob"],
                             mod211=rec["mod211"])
        return out
    core = load_core(); mod211 = core["mod211"]
    regions = ["europe", "asia", "monitor", "snow", ""]
    out = {}
    for side, token in (("L", "handleft"), ("R", "handright")):
        cands = [(n, p) for n, p in arcs.items() if token in n.lower()]
        if not cands:
            raise RuntimeError(f"master has no hand arc for side {side}")
        def rank(item):
            low = item[0].lower()
            for i, r in enumerate(regions):
                if r and r in low:
                    return i
            return len(regions)
        cands.sort(key=rank)
        for name, path in cands:
            rows = arc_entries(path)
            mods = [r for r in rows if r[0].lower().endswith(".mod")]
            if not mods:
                continue
            mod_row = mods[0]
            mod_blob = core["arc"].read_entry(path, *mod_row[1:])
            m = mod211.Mod211.parse(mod_blob)
            if m.boneCount == 17:
                out[side] = dict(arc_name=name, arc_path=path, mod_name=mod_row[0], mod_blob=mod_blob, mod211=m)
                break
        if side not in out:
            raise RuntimeError(f"master has no 17-bone hand template for side {side}")
    return out


def hide_mod_blob(blob):
    """Keep skeleton/topology but suppress every original draw pass (prevents double head/face/hands)."""
    core = load_core()
    mod211 = core["mod211"]
    m = mod211.Mod211.parse(blob)
    for mesh in m.meshes:
        mesh.lod = 0
        mesh.lodMask = 0
    tri = m.faces.reshape(-1, 3)
    if len(tri):
        tri[:, 1:] = tri[:, 0:1]
    return m.serialize()
