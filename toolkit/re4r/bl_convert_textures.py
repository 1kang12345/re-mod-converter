"""Blender script: PNG -> BC7 DDS (Modding Toolkit texconv_native) -> RE4R .tex.143221013 (RE Mesh Editor).

Usage: blender -b --python-exit-code 1 -P toolkit/re4r/bl_convert_textures.py -- <prep_dir> <tex_out_dir> <dds_dir>
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\tools\blender\portable\scripts\addons")
from Modding_Toolkit.core import texconv_native as tcn
from RE_Mesh_Editor.modules.tex.re_tex_utils import DDSToTex
from RE_Mesh_Editor.modules.tex.file_re_tex import RE_TexFile

TEX_VERSION = 143221013
TEX_FORMAT_BC7 = 99


def main(prep_dir, out_dir, dds_dir):
    prep = Path(prep_dir); out = Path(out_dir); dds = Path(dds_dir)
    out.mkdir(parents=True, exist_ok=True); dds.mkdir(parents=True, exist_ok=True)
    meta = json.loads((prep / "prepared.json").read_text("utf-8"))
    report = []
    for t in meta["textures"]:
        key = t["key"]; png = Path(t["png"])
        dds_path = tcn.convert_to_dds(str(png), "BC7_UNORM_SRGB", str(dds), generate_mips=True)
        dds_path = Path(dds_path)
        if not dds_path.is_file():
            cands = list(dds.glob(f"*{key}*.dds"))
            assert cands, (key, dds_path)
            dds_path = cands[0]
        tex_path = out / (t["tex_name"] + f".{TEX_VERSION}")
        DDSToTex([str(dds_path)], TEX_VERSION, str(tex_path))
        tf = RE_TexFile(); tf.read(str(tex_path)); h = tf.tex.header
        assert (h.width, h.height) == (t["width"], t["height"]), (key, h.width, h.height, t["width"], t["height"])
        assert h.version == TEX_VERSION and h.format == TEX_FORMAT_BC7, (key, h.version, h.format)
        rec = dict(key=key, tex=tex_path.name, png=str(png), png_sha256=hashlib.sha256(png.read_bytes()).hexdigest(),
                   dds=str(dds_path), dds_bytes=dds_path.stat().st_size, tex_bytes=tex_path.stat().st_size,
                   width=h.width, height=h.height, mips=int(h.mipCount), format=int(h.format),
                   version=int(h.version), tex_sha256=hashlib.sha256(tex_path.read_bytes()).hexdigest())
        report.append(rec)
        print(f"[textures] {key}: {h.width}x{h.height} mips={h.mipCount} fmt={h.format} -> {tex_path.name}")
    (prep / "texture_conversion.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print("[textures] converted", len(report), "textures")


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:]
    main(argv[0], argv[1], argv[2])
