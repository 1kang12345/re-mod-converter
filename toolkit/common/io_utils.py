"""Shared helpers for the universal conversion toolkit (plain Python, no Blender)."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Local tool locations (overridable through environment variables).
BLENDER = Path(os.environ.get("CONV_BLENDER", r"D:\tools\blender\blender.exe"))
BLENDER_ADDONS = Path(os.environ.get("CONV_BLENDER_ADDONS", r"D:\tools\blender\portable\scripts\addons"))
RE6_EDITOR = Path(os.environ.get("CONV_RE6_EDITOR", r"D:\tools\blender\portable\extensions\user_default\re6_model_editor"))
CODEX_GUI = Path(os.environ.get("CONV_CODEX_GUI", r"D:\tools\arctool\codex-gui"))
ARCTOOL = Path(os.environ.get("CONV_ARCTOOL", r"D:\tools\arctool\fluffyquack\ARCtool.exe"))
SEVENZIP = Path(os.environ.get("CONV_7Z", r"D:\tools\7zip\7z.exe"))
_REPO_ASSISTANT = ROOT / "re6-mod-assistant" / "cli.mjs"
_DEFAULT_ASSISTANT = _REPO_ASSISTANT if _REPO_ASSISTANT.is_file() else Path.home() / "re6-mod-assistant" / "cli.mjs"
ASSISTANT_CLI = Path(os.environ.get("CONV_ASSISTANT_CLI", str(_DEFAULT_ASSISTANT)))


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p) -> str:
    return sha256_bytes(Path(p).read_bytes())


def read_json(p):
    return json.loads(Path(p).read_text("utf-8"))


def write_json(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), "utf-8")


def ensure_dir(p) -> Path:
    p = Path(p)
    p.mkdir(parents=True, exist_ok=True)
    return p


def run(cmd, cwd=None, timeout=1800, log_path=None, env=None, check=True):
    """Run a subprocess (no shell), capture combined output, optionally log it."""
    cmd = [str(x) for x in cmd]
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=timeout, env=env)
    if log_path:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        Path(log_path).write_bytes(proc.stdout)
    if check and proc.returncode != 0:
        tail = proc.stdout[-2000:].decode("utf-8", "replace")
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{tail}")
    return proc


def run_python_script(script, args, log_path=None, timeout=1800, check=True):
    """Run a system-Python helper script in a child process with UTF-8 stdio."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return run([sys.executable, "-X", "utf8", str(script), *[str(a) for a in args]],
               log_path=log_path, timeout=timeout, env=env, check=check)


def run_blender(script, args, log_path=None, timeout=1800, check=True):
    """Run a Blender headless helper script (args passed after `--`)."""
    cmd = [str(BLENDER), "-b", "--python-exit-code", "1", "-P", str(script), "--", *[str(a) for a in args]]
    return run(cmd, log_path=log_path, timeout=timeout, check=check)
