"""Blender-side helpers for the RE4R backend (imported by the bl_*.py scripts)."""
from __future__ import annotations

import sys
from pathlib import Path

ADDONS = Path(r"D:\tools\blender\portable\scripts\addons")
if str(ADDONS) not in sys.path:
    sys.path.insert(0, str(ADDONS))


def load_re_mesh_editor():
    """Import RE Mesh Editor mesh/mdf modules and apply the writer string bugfix."""
    from RE_Mesh_Editor.modules import gen_functions as gf
    from RE_Mesh_Editor.modules.mesh import file_re_mesh as fmesh
    from RE_Mesh_Editor.modules.mdf import file_re_mdf as fmdf

    def _read_string(fo):
        buf = bytearray()
        while True:
            c = fo.read(1)
            if not c or c == b"\x00":
                break
            buf.extend(c)
        return buf.decode("utf-8", "replace")

    gf.read_string = _read_string
    fmesh.read_string = _read_string
    fmdf.read_string = _read_string
    return dict(gf=gf, fmesh=fmesh, fmdf=fmdf,
                readREMesh=fmesh.readREMesh, writeREMesh=fmesh.writeREMesh,
                ParsedREMeshToREMesh=fmesh.ParsedREMeshToREMesh,
                AABB=fmesh.AABB, Sphere=fmesh.Sphere,
                ParsedREMesh=__import__("RE_Mesh_Editor.modules.mesh.re_mesh_parse", fromlist=["ParsedREMesh"]).ParsedREMesh,
                SubMesh=__import__("RE_Mesh_Editor.modules.mesh.re_mesh_parse", fromlist=["SubMesh"]).SubMesh,
                LODLevel=__import__("RE_Mesh_Editor.modules.mesh.re_mesh_parse", fromlist=["LODLevel"]).LODLevel,
                VisconGroup=__import__("RE_Mesh_Editor.modules.mesh.re_mesh_parse", fromlist=["VisconGroup"]).VisconGroup,
                readMDF=fmdf.readMDF, writeMDF=fmdf.writeMDF, MDFFile=fmdf.MDFFile)
