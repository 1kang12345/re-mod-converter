"""Dynamic material atlas builder for RE6: rect packing + gutter + hue-preserving highlight cap
+ DXT1/BC1 `.tex` container + neutral flat normal map generation.

All layout is computed from the source materials at run time (no fixed slot tables).
"""
from __future__ import annotations

import io
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image

from ..common.adaptive_rig import texture_for_material
from ..common.io_utils import read_json, write_json
from .re6core import load_core


# --------------------------------------------------------------------------- highlight cap
def clamp_levels(rgb, cap=232):
    """Scale down any pixel whose max channel exceeds `cap` uniformly (hue preserving)."""
    if cap is None or cap >= 255:
        return np.asarray(rgb, dtype=np.uint8)
    a = np.asarray(rgb, dtype=np.float32)
    mx = a.max(-1, keepdims=True)
    scale = np.minimum(1.0, float(cap) / np.maximum(mx, 1.0))
    return np.rint(a * scale).astype(np.uint8)


def level_stats(before, after, cap=232):
    b = np.asarray(before); a = np.asarray(after)
    st = dict(pixels=int(b.shape[0] * b.shape[1]), cap=cap,
              before_max=int(b.max()), after_max=int(a.max()),
              before_mean_rgb=np.round(b.reshape(-1, 3).mean(0), 3).tolist(),
              after_mean_rgb=np.round(a.reshape(-1, 3).mean(0), 3).tolist())
    clipped = b.max(-1) > cap
    st["clipped_pixels"] = int(clipped.sum())
    st["clipped_pct"] = round(float(clipped.mean() * 100), 3) if clipped.size else 0.0
    if clipped.any():
        bc = b[clipped].reshape(-1, 3).astype(np.float32)
        ac = a[clipped].reshape(-1, 3).astype(np.float32)
        sat = bc.max(1) - bc.min(1)
        st["clipped_saturated_pixels"] = int((sat > 2).sum())
        if (sat > 2).any():
            bm = bc[sat > 2].max(1, keepdims=True)
            am = ac[sat > 2].max(1, keepdims=True)
            st["max_hue_ratio_error"] = round(float(np.abs(bc[sat > 2] / bm - ac[sat > 2] / am).max()), 6)
    return st


# --------------------------------------------------------------------------- rect packing
def _prune(rects):
    keep = []
    rects = sorted(set(rects), key=lambda r: -(r[2] * r[3]))
    for i, r in enumerate(rects):
        inside = False
        for k in keep:
            if r[0] >= k[0] and r[1] >= k[1] and r[0] + r[2] <= k[0] + k[2] and r[1] + r[3] <= k[1] + k[3]:
                inside = True
                break
        if not inside:
            keep.append(r)
    return keep


def pack_rects(sizes, W, H, gutter=12, free_rects=None):
    """MaxRects (best short side fit) rectangle packer.

    sizes: {key: (inner_w, inner_h)}.  Each tile reserves ``gutter`` px on all sides.
    Returns {key: (x, y, inner_w, inner_h)} where (x,y) is the inner top-left, or None.
    """
    free = [(0, 0, W, H)] if free_rects is None else list(free_rects)
    out = {}
    order = sorted(sizes.items(), key=lambda kv: -(kv[1][0] * kv[1][1]))
    for key, (w, h) in order:
        pw, ph = w + 2 * gutter, h + 2 * gutter
        best = None
        for (fx, fy, fw, fh) in free:
            if pw <= fw and ph <= fh:
                score = (min(fw - pw, fh - ph), max(fw - pw, fh - ph))
                if best is None or score < best[0]:
                    best = (score, (fx, fy, fw, fh))
        if best is None:
            return None
        fx, fy, fw, fh = best[1]
        out[key] = (fx + gutter, fy + gutter, int(w), int(h))
        px, py = fx, fy
        new = []
        for (rx, ry, rw, rh) in free:
            if px >= rx + rw or px + pw <= rx or py >= ry + rh or py + ph <= ry:
                new.append((rx, ry, rw, rh))
                continue
            if px > rx:
                new.append((rx, ry, px - rx, rh))
            if px + pw < rx + rw:
                new.append((px + pw, ry, rx + rw - (px + pw), rh))
            if py > ry:
                new.append((rx, ry, rw, py - ry))
            if py + ph < ry + rh:
                new.append((rx, py + ph, rw, ry + rh - (py + ph)))
        free = _prune(new)
    return out


def _round4(x):
    return max(16, int(round(x / 4.0)) * 4)


def choose_tile_layout(source, parts, strategies, atlas_size=4096, gutter=12,
                       explicit_slots=None, max_tile=2048, fill_budget=0.78):
    """Determine tile sizes and pack them. Returns (layout, pack_info, fill_factor).

    explicit_slots: optional {material_index: (grid_x, grid_y, cells)} on a 512 px grid
                    (kept for reproducible layouts); otherwise dynamic MaxRects packing.
    """
    texinfo = source.texture_info()
    active = [mi for mi in range(len(source.materials)) if strategies.get(mi, "opaque") != "skip"]
    if explicit_slots is not None:
        grid = 512
        sizes = {}
        occupied = np.zeros((atlas_size // grid, atlas_size // grid), bool)
        fixed = {}
        for mi in active:
            if mi in explicit_slots:
                gx, gy, cells = explicit_slots[mi]
                inner = cells * grid - 2 * gutter
                fixed[mi] = (gx * grid + gutter, gy * grid + gutter, inner, inner)
                occupied[gy:gy + cells, gx:gx + cells] = True
        free_rects = []
        # remaining cells are offered as one large free rect row by row (simple, deterministic)
        for y in range(occupied.shape[0]):
            x = 0
            while x < occupied.shape[1]:
                if not occupied[y, x]:
                    x0 = x
                    while x < occupied.shape[1] and not occupied[y, x]:
                        x += 1
                    free_rects.append((x0 * grid, y * grid, (x - x0) * grid, grid))
                else:
                    x += 1
        for mi in active:
            if mi not in fixed:
                sizes[mi] = (_round4(grid - 2 * gutter), _round4(grid - 2 * gutter))
        packed = pack_rects(sizes, atlas_size, atlas_size, gutter, free_rects=free_rects)
        if packed is None:
            raise RuntimeError("explicit slot layout does not fit the remaining free cells")
        packed.update(fixed)
        return packed, dict(mode="explicit_slots", atlas_size=atlas_size, gutter=gutter)
    # dynamic: desired size proportional to sqrt(texture area), clamped, fitted by a global factor
    sizes = {}
    for mi in active:
        rec = texinfo[mi]
        p = source.materials[mi].get("texture_abs")
        if p and Path(p).is_file():
            with Image.open(p) as im:
                sw, sh = im.size
        else:
            sw = sh = 8
        scale0 = min(1.0, max_tile / max(sw, sh))
        tw, th = max(1.0, sw * scale0), max(1.0, sh * scale0)
        sizes[mi] = [tw, th]
    factor = 1.0
    for attempt in range(80):
        cand = {mi: (max(16, _round4(w * factor)), max(16, _round4(h * factor))) for mi, (w, h) in sizes.items()}
        total_area = sum((w + 2 * gutter) * (h + 2 * gutter) for w, h in cand.values())
        if total_area > fill_budget * atlas_size * atlas_size and factor > 0.02:
            factor *= math.sqrt(fill_budget * atlas_size * atlas_size / total_area) * 0.985
            continue
        packed = pack_rects(cand, atlas_size, atlas_size, gutter)
        if packed is not None:
            fill = total_area / float(atlas_size * atlas_size)
            return packed, dict(mode="dynamic", atlas_size=atlas_size, gutter=gutter,
                                attempts=attempt + 1, scale_factor=round(factor, 5),
                                estimated_area_fill=round(fill, 4))
        factor *= 0.93
    raise RuntimeError("could not pack materials into atlas")


def _wrap_pad(rgb, g):
    if g <= 0:
        return rgb
    return np.pad(rgb, ((g, g), (g, g), (0, 0)), mode="wrap")


def build_atlas(source, parts=None, strategies=None, atlas_size=4096, gutter=12,
                highlight_cap=232, explicit_slots=None, bg_overrides=None, out_preview=None):
    """Compose the RE6 body atlas (RGB) and return layout/materials table/statistics."""
    texinfo = source.texture_info()
    strategies = dict(strategies or {})
    for mi, rec in parts["translucent"].items() if parts else []:
        strategies.setdefault(mi, "opaque")
    layout, pack_info = choose_tile_layout(source, parts, strategies, atlas_size, gutter, explicit_slots)
    canvas = np.full((atlas_size, atlas_size, 4), 255, dtype=np.uint8)
    table = []
    raw_samples = []
    clamped_samples = []
    for mi, m in enumerate(source.materials):
        rec = dict(index=mi, source=m["name"], texture=m.get("tex"), triangles=int(m["end"] - m["start"]),
                   strategy=strategies.get(mi, "opaque"))
        if mi not in layout:
            rec["excluded"] = True
            table.append(rec)
            continue
        x, y, w, h = layout[mi]
        strat = strategies.get(mi, "opaque")
        img = texture_for_material(source, mi, "keep" if strat == "keep" else "opaque",
                                   bg=(bg_overrides or {}).get(mi), texinfo=texinfo)
        if img is None:
            rec["excluded"] = True
            table.append(rec)
            continue
        if img.ndim == 3 and img.shape[2] == 4:
            # DXT1 has no alpha: composite 'keep' RGBA over the material's background heuristic
            a = img.astype(np.float32); al = a[..., 3:4] / 255.0
            bgc = np.array((bg_overrides or {}).get(mi, texinfo[mi].get("opaque_bg", (255, 255, 255))), dtype=np.float32)
            img = np.clip(np.rint(a[..., :3] * al + bgc * (1 - al)), 0, 255).astype(np.uint8)
        rgb = Image.fromarray(img[:, :, :3].astype(np.uint8), "RGB").resize((w, h), Image.Resampling.LANCZOS)
        rgb = np.asarray(rgb)
        raw_samples.append(rgb.reshape(-1, 3))
        rgb = clamp_levels(rgb, highlight_cap)
        clamped_samples.append(rgb.reshape(-1, 3))
        g = min(gutter, max(0, min(w, h) // 4))
        padded = _wrap_pad(rgb, g)
        x0, y0 = x - g, y - g
        canvas[y0:y0 + padded.shape[0], x0:x0 + padded.shape[1], :3] = padded
        rec.update(x=int(x), y=int(y), w=int(w), h=int(h), gutter=int(g),
                   tile=[int(x - g), int(y - g), int(w + 2 * g), int(h + 2 * g)],
                   atlas_uv=[round(x / atlas_size, 6), round(y / atlas_size, 6),
                             round(w / atlas_size, 6), round(h / atlas_size, 6)])
        table.append(rec)
    before = np.concatenate(raw_samples, axis=0); after = np.concatenate(clamped_samples, axis=0)
    stats = level_stats(before, after, highlight_cap)
    stats["pack"] = pack_info
    stats["atlas_size"] = atlas_size
    stats["materials_packed"] = sum(1 for r in table if "x" in r)
    stats["materials_excluded"] = sum(1 for r in table if r.get("excluded"))
    # occupancy sanity: no two inner rects overlap and every rect stays inside the atlas
    occ = np.zeros((atlas_size, atlas_size), dtype=np.int16)
    for r in table:
        if "x" not in r:
            continue
        x, y, w, h = r["x"], r["y"], r["w"], r["h"]
        assert 0 <= x and 0 <= y and x + w <= atlas_size and y + h <= atlas_size, r
        assert occ[y:y + h, x:x + w].max() == 0, ("overlap", r)
        occ[y:y + h, x:x + w] += 1
    stats["inner_occupied_px"] = int((occ > 0).sum())
    stats["inner_fill"] = round(float((occ > 0).mean()), 4)
    if out_preview:
        Image.fromarray(canvas[:, :, :3]).save(out_preview)
    return dict(canvas=canvas, layout=layout, table=table, stats=stats, atlas_size=atlas_size, gutter=gutter)


# --------------------------------------------------------------------------- .tex builders
def build_bc1_tex(img_rgba, template_tex, quality=20, mips=None):
    """Encode an RGBA image to BC1/DXT1 `.tex`, copying the master template header."""
    core = load_core(); bc, tex, cx = core["bc"], core["tex"], core["cx"]
    img = np.asarray(img_rgba)
    if img.shape[2] == 3:
        img = np.concatenate([img, np.full(img.shape[:2] + (1,), 255, np.uint8)], axis=2)
    size = img.shape[0]
    assert img.shape[0] == img.shape[1] and (size & (size - 1)) == 0, img.shape
    if mips is None:
        mips = int(math.log2(size)) + 1
    new = bc.build_tex(img, tex.BC1, quality, mips)
    t = tex.parse(new)
    assert (t.width, t.height, t.mips, t.layout) == (size, size, mips, "BC1"), (t.width, t.height, t.mips, t.layout)
    dds = tex.to_dds(new)
    body = tex.from_dds(template_tex, dds)
    _, parsed = cx.parse_texture_file(body)
    ind = cx.convert_to_dds(parsed)
    assert ind[84:88] == b"DXT1", ind[84:88]
    assert ind[128:] == dds[128:], "codex independent decode differs from encoded DDS payload"
    return body, dds


def neutral_normal_tex(template_tex, cap_g=128, cap_a=128):
    """Build a flat neutral BC3 normal map by reusing the template's header/offsets.

    The uniform BC3 block decodes to RGBA (255, 128, 255, 128) in standard DXT5:
    alpha endpoints 128/128; DXT1 colour endpoints 0xFC1F/0xFBFF with palette index 2.
    """
    core = load_core(); tex, cx = core["tex"], core["cx"]
    oldt = tex.parse(template_tex)
    assert oldt.layout == "BC3", oldt.layout
    block = bytes([cap_a, cap_a, 0, 0, 0, 0, 0, 0]) + struct.pack("<HHI", 0xFC1F, 0xFBFF, 0xAAAAAAAA)
    payload_len = len(template_tex) - oldt.payload_start
    assert payload_len % 16 == 0
    out = template_tex[:oldt.payload_start] + block * (payload_len // 16)
    assert len(out) == len(template_tex)
    dd = tex.to_dds(out)
    arr = np.asarray(Image.open(io.BytesIO(dd)).convert("RGBA"))
    assert arr[:, :, 0].min() == 255 and arr[:, :, 2].min() == 255
    assert arr[:, :, 1].min() == arr[:, :, 1].max() == cap_g, (arr[:, :, 1].min(), arr[:, :, 1].max())
    assert arr[:, :, 3].min() == arr[:, :, 3].max() == cap_a, (arr[:, :, 3].min(), arr[:, :, 3].max())
    _, parsed = cx.parse_texture_file(out)
    cdd = cx.convert_to_dds(parsed)
    assert cdd[84:88] == b"DXT5" and cdd[128:] == dd[128:]
    return out


def probe_tex(tex_blob):
    core = load_core(); tex, cx = core["tex"], core["cx"]
    t = tex.parse(tex_blob)
    dd = tex.to_dds(tex_blob)
    arr = np.asarray(Image.open(io.BytesIO(dd)).convert("RGBA"))
    _, parsed = cx.parse_texture_file(tex_blob)
    cdd = cx.convert_to_dds(parsed)
    return dict(width=t.width, height=t.height, mips=t.mips, layout=t.layout, bytes=len(tex_blob),
                fourcc=dd[84:88].decode("ascii"),
                codex_payload_match=bool(cdd[128:] == dd[128:]),
                rgb_uniform=[int(arr[..., c].min()) == int(arr[..., c].max()) for c in range(3)],
                G_unique=[int(arr[:, :, 1].min()), int(arr[:, :, 1].max())],
                A_unique=[int(arr[:, :, 3].min()), int(arr[:, :, 3].max())])
