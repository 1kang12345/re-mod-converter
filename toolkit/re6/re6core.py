"""Locate and import the read-only RE6 Model Editor / Code X tool modules."""
from __future__ import annotations

import sys

from ..common.io_utils import CODEX_GUI, RE6_EDITOR

_LOADED = None


def load_core():
    global _LOADED
    if _LOADED is not None:
        return _LOADED
    for p in (str(RE6_EDITOR), str(CODEX_GUI)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from core import arc, bc, tex, mrl, mod211, model, validate  # noqa: F401
    import codex_re6_tex_codec as cx  # noqa: F401
    _LOADED = dict(arc=arc, bc=bc, tex=tex, mrl=mrl, mod211=mod211, model=model, validate=validate, cx=cx)
    return _LOADED
