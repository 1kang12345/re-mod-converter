"""Generic RE6 (PC / DX9) mod deployer / restorer.

Works with any RE6 mod zip that follows the standard Fluffy-style layout::

    <TopDir>/nativePC/arc/DX9/*.arc      runtime files -> copied into the game root
    <TopDir>/modinfo.ini, Readme.txt      metadata (ignored here)

Usage (from the repository root)::

    python -m toolkit.re6.deploy <mod.zip> --game "<RE6 game root>" [status|install|restore]
                                  [--backup <dir>] [--json]

``status`` is read-only. ``install`` and ``restore`` are the only commands that
write into the game directory: they refuse while BH6.exe / RE6.exe /
Modmanager.exe are running, keep a hash-verified backup of every touched file,
replace files one by one, verify all hashes afterwards and roll back on failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

GAME_PROCESSES = ("bh6.exe", "re6.exe", "modmanager.exe")
RUNTIME_SUBDIR = "nativePC/arc/DX9"
MANIFEST_NAME = "manifest.json"


class DeployError(RuntimeError):
    """Raised when a deploy operation is refused or fails."""


# --------------------------------------------------------------------------- helpers
def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_move(src: Path, dst: Path) -> None:
    os.replace(src, dst)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _default_backup(zip_path: Path) -> Path:
    return zip_path.parent / ("backup_" + zip_path.stem)


def _game_root(game_dir) -> Path:
    game = Path(game_dir).resolve()
    if not (game / "nativePC").is_dir():
        raise DeployError(f"not a RE6 game root (missing nativePC/): {game}")
    return game


def running_processes():
    """Return running RE6 / mod-manager processes as ``[{'name', 'pid'}]``."""
    names = set(GAME_PROCESSES)
    found = []
    try:
        import psutil  # optional dependency
    except Exception:
        psutil = None
    if psutil is not None:
        for p in psutil.process_iter(["name", "pid"]):
            n = (p.info.get("name") or "").lower()
            if n in names:
                found.append({"name": n, "pid": p.info.get("pid")})
        return found
    if os.name == "nt":
        import csv
        import io
        import subprocess

        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="ignore").stdout
        for row in csv.reader(io.StringIO(out)):
            if row and row[0].lower() in names:
                found.append({"name": row[0].lower(), "pid": row[1] if len(row) > 1 else None})
    return found


def _check_running() -> None:
    procs = running_processes()
    if procs:
        desc = ", ".join(sorted({p["name"] for p in procs}))
        raise DeployError(f"exit the game and mod manager first (running: {desc})")


def list_package(zip_path: Path, subdir: str = RUNTIME_SUBDIR):
    """Parse a mod zip and return ``(top_dir, {game_relative_path: {member, sha256}})``.

    The zip must contain exactly one top-level directory. Only files below
    ``<top>/<subdir>/`` are treated as runtime files; metadata such as
    ``modinfo.ini`` or a Readme is ignored.
    """
    zip_path = Path(zip_path)
    with zipfile.ZipFile(zip_path) as z:
        bad = z.testzip()
        if bad is not None:
            raise DeployError(f"corrupt zip entry: {bad}")
        names = [n for n in z.namelist() if not n.endswith("/")]
        if not names:
            raise DeployError(f"empty package: {zip_path}")
        tops = {n.split("/", 1)[0] for n in names if "/" in n}
        if len(tops) != 1:
            raise DeployError(f"expected a single top-level directory, found: {sorted(tops)}")
        top = next(iter(tops))
        prefix = f"{top}/{subdir.strip('/')}/".lower()
        files = {}
        for n in names:
            if not n.lower().startswith(prefix):
                continue
            rel = n[len(prefix):]
            parts = rel.split("/")
            if not rel or ".." in parts or rel.startswith("/") or "\\" in rel:
                raise DeployError(f"unsafe path in package: {n}")
            files[f"{subdir.strip('/')}/{rel}"] = {"member": n, "sha256": sha_bytes(z.read(n))}
    if not files:
        raise DeployError(f"no runtime files under <top>/{subdir}/ in {zip_path.name}")
    return top, files


def _inventory(game: Path, rels) -> dict:
    inv = {}
    for rel in rels:
        f = game / Path(rel)
        inv[rel] = sha_file(f) if f.is_file() else None
    return inv


def _original_path(backup_dir: Path, rel: str) -> Path:
    return backup_dir / "original" / Path(rel)


def _load_manifest(backup_dir: Path):
    p = backup_dir / MANIFEST_NAME
    if not p.is_file():
        return None
    data = json.loads(p.read_text("utf-8"))
    if data.get("schema") != 1 or not isinstance(data.get("files"), dict):
        raise DeployError(f"unrecognised manifest: {p}")
    return data


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, path)


def _allowed_states(rec: dict, package_sha=None) -> set:
    """Hashes the current game file may legitimately have before we touch it."""
    states = set()
    states.add(rec.get("original"))  # None means "did not exist originally"
    if rec.get("installed") is not None:
        states.add(rec["installed"])
    if package_sha is not None:
        states.add(package_sha)
    return states


def _check_backup_integrity(backup_dir: Path, manifest: dict) -> None:
    for rel, rec in manifest["files"].items():
        bp = _original_path(backup_dir, rel)
        orig = rec.get("original")
        if orig is None:
            if bp.exists():
                raise DeployError(f"unexpected backup file for originally-missing file: {rel}")
        elif not bp.is_file() or sha_file(bp) != orig:
            raise DeployError(f"backup file missing or modified: {bp}")


def _prepare_manifest(backup_dir: Path, zip_path: Path, game: Path, files: dict, inv: dict) -> dict:
    """Load the backup manifest, or create missing records from the current game state."""
    manifest = _load_manifest(backup_dir)
    if manifest is None:
        manifest = {
            "schema": 1,
            "package": zip_path.name,
            "package_sha256": sha_file(zip_path),
            "created": _now(),
            "files": {},
        }
    else:
        _check_backup_integrity(backup_dir, manifest)
    for rel in files:
        if rel in manifest["files"]:
            continue
        cur = inv[rel]
        rec = {"original": cur, "installed": None, "installed_package": None}
        manifest["files"][rel] = rec
        if cur is not None:
            dst = _original_path(backup_dir, rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(game / Path(rel), dst)
            if sha_file(dst) != cur:
                raise DeployError(f"backup copy mismatch: {rel}")
    return manifest


def _rollback(game: Path, rollback_dir: Path, changed, before: dict) -> None:
    for rel in reversed(changed):
        dst = game / Path(rel)
        rp = rollback_dir / Path(rel)
        if rp.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".rollback")
            shutil.copy2(rp, tmp)
            os.replace(tmp, dst)
        elif before.get(rel) is None:
            if dst.exists():
                dst.unlink()
        else:
            raise DeployError(f"cannot roll back {rel}: rollback copy is missing")
    after = _inventory(game, list(before))
    if after != before:
        raise DeployError("rollback verification failed; inspect the game directory manually")


# --------------------------------------------------------------------------- commands
def package_status(zip_path, game_dir, backup_dir=None) -> dict:
    """Read-only: classify every game file of the package as package / original / other."""
    zip_path = Path(zip_path).resolve()
    game = _game_root(game_dir)
    backup = Path(backup_dir).resolve() if backup_dir else _default_backup(zip_path)
    top, files = list_package(zip_path)
    manifest = _load_manifest(backup)
    rels = sorted(files)
    inv = _inventory(game, rels)
    pkg = {rel: files[rel]["sha256"] for rel in rels}
    if manifest is not None:
        originals = {rel: manifest["files"].get(rel, {}).get("original") for rel in rels}
        matches_pkg = sum(1 for r in rels if inv[r] == pkg[r])
        matches_orig = sum(1 for r in rels if inv[r] == originals[r])
        other = [r for r in rels if inv[r] != pkg[r] and inv[r] != originals[r]]
    else:
        matches_pkg = sum(1 for r in rels if inv[r] == pkg[r])
        matches_orig = None
        other = [r for r in rels if inv[r] != pkg[r]]
    return {
        "mode": "status",
        "package": str(zip_path),
        "top": top,
        "game": str(game),
        "backup": str(backup),
        "has_backup": manifest is not None,
        "files": len(rels),
        "matches_package": matches_pkg,
        "matches_original": matches_orig,
        "other": other,
        "running": [p["name"] for p in running_processes()],
    }


def install_package(zip_path, game_dir, backup_dir=None) -> dict:
    """Back up the current files (first run), replace them from the package, verify, roll back on error."""
    zip_path = Path(zip_path).resolve()
    game = _game_root(game_dir)
    backup = Path(backup_dir).resolve() if backup_dir else _default_backup(zip_path)
    zip_sha = sha_file(zip_path)
    files = list_package(zip_path)[1]
    rels = sorted(files)
    pkg = {rel: files[rel]["sha256"] for rel in rels}
    _check_running()
    inv = _inventory(game, rels)
    manifest = _prepare_manifest(backup, zip_path, game, files, inv)
    unknown = [rel for rel in rels if inv[rel] not in _allowed_states(manifest["files"][rel], pkg[rel])]
    if unknown:
        raise DeployError("game files are in an unknown state (refusing to overwrite): " + ", ".join(unknown))
    to_change = [rel for rel in rels if inv[rel] != pkg[rel]]
    if not to_change:
        return {
            "mode": "install", "package": str(zip_path), "game": str(game), "backup": str(backup),
            "files": len(rels), "changed": [], "already_installed": True,
        }
    run_dir = backup / "runs" / f"{datetime.now().astimezone().strftime('%Y%m%d_%H%M%S_%f')}_install"
    stage, rollback = run_dir / "stage", run_dir / "rollback"
    stage.mkdir(parents=True)
    changed = []
    try:
        with zipfile.ZipFile(zip_path) as z:
            for rel in to_change:
                data = z.read(files[rel]["member"])
                if sha_bytes(data) != pkg[rel]:
                    raise DeployError(f"package entry hash changed while reading: {rel}")
                sp = stage / Path(rel)
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_bytes(data)
                cur = game / Path(rel)
                if cur.is_file():
                    rp = rollback / Path(rel)
                    rp.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(cur, rp)
                    if sha_file(rp) != inv[rel]:
                        raise DeployError(f"rollback copy mismatch: {rel}")
        _save_json(run_dir / "before.json", {
            "game": str(game), "backup": str(backup), "package": zip_path.name,
            "package_sha256": zip_sha, "files": {rel: inv[rel] for rel in rels},
        })
        for rel in to_change:
            _check_running()
            dst = game / Path(rel)
            if dst.is_file():
                if sha_file(dst) != inv[rel]:
                    raise DeployError(f"file changed during install: {rel}")
            elif inv[rel] is not None:
                raise DeployError(f"file disappeared during install: {rel}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            _atomic_move(stage / Path(rel), dst)
            changed.append(rel)
        after = _inventory(game, rels)
        bad = [rel for rel in rels if after[rel] != pkg[rel]]
        if bad:
            raise DeployError("post-install verification failed: " + ", ".join(bad))
    except BaseException:
        if changed:
            _rollback(game, rollback, changed, inv)
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    for rel in rels:
        rec = manifest["files"].setdefault(rel, {"original": None})
        rec["installed"] = pkg[rel]
        rec["installed_package"] = zip_path.name
    manifest["package"] = zip_path.name
    manifest["package_sha256"] = zip_sha
    manifest["updated"] = _now()
    _save_json(backup / MANIFEST_NAME, manifest)
    _save_json(run_dir / "verified.json", {
        "mode": "install", "time": _now(), "package": str(zip_path), "package_sha256": zip_sha,
        "game": str(game), "backup": str(backup), "changed": changed, "files": after,
    })
    shutil.rmtree(stage, ignore_errors=True)
    shutil.rmtree(rollback, ignore_errors=True)
    return {
        "mode": "install", "package": str(zip_path), "game": str(game), "backup": str(backup),
        "files": len(rels), "changed": changed, "already_installed": False, "log": str(run_dir / "verified.json"),
    }


def restore_package(zip_path, game_dir, backup_dir=None) -> dict:
    """Put the originally backed-up files back (deleting files that did not exist before install)."""
    zip_path = Path(zip_path).resolve()
    game = _game_root(game_dir)
    backup = Path(backup_dir).resolve() if backup_dir else _default_backup(zip_path)
    manifest = _load_manifest(backup)
    if manifest is None:
        raise DeployError(f"no backup manifest found in {backup}")
    _check_running()
    rels = sorted(manifest["files"])
    _check_backup_integrity(backup, manifest)
    inv = _inventory(game, rels)
    unknown = [rel for rel in rels if inv[rel] not in _allowed_states(manifest["files"][rel])]
    if unknown:
        raise DeployError("game files are in an unknown state (refusing to restore): " + ", ".join(unknown))
    to_restore = [rel for rel in rels if inv[rel] != manifest["files"][rel].get("original")]
    if not to_restore:
        return {
            "mode": "restore", "package": str(zip_path), "game": str(game), "backup": str(backup),
            "files": len(rels), "changed": [], "already_restored": True,
        }
    run_dir = backup / "runs" / f"{datetime.now().astimezone().strftime('%Y%m%d_%H%M%S_%f')}_restore"
    stage, rollback = run_dir / "stage", run_dir / "rollback"
    stage.mkdir(parents=True)
    changed = []
    try:
        for rel in to_restore:
            cur = game / Path(rel)
            if cur.is_file():
                rp = rollback / Path(rel)
                rp.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cur, rp)
                if sha_file(rp) != inv[rel]:
                    raise DeployError(f"rollback copy mismatch: {rel}")
            orig = manifest["files"][rel].get("original")
            if orig is not None:
                sp = stage / Path(rel)
                sp.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(_original_path(backup, rel), sp)
                if sha_file(sp) != orig:
                    raise DeployError(f"backup copy mismatch: {rel}")
        for rel in to_restore:
            _check_running()
            dst = game / Path(rel)
            orig = manifest["files"][rel].get("original")
            if orig is None:
                if dst.exists():
                    dst.unlink()
            else:
                if dst.is_file() and sha_file(dst) != inv[rel]:
                    raise DeployError(f"file changed during restore: {rel}")
                dst.parent.mkdir(parents=True, exist_ok=True)
                _atomic_move(stage / Path(rel), dst)
            changed.append(rel)
        after = _inventory(game, rels)
        bad = [rel for rel in rels if after[rel] != manifest["files"][rel].get("original")]
        if bad:
            raise DeployError("post-restore verification failed: " + ", ".join(bad))
    except BaseException:
        if changed:
            _rollback(game, rollback, changed, inv)
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    for rel in rels:
        manifest["files"][rel]["installed"] = None
        manifest["files"][rel]["installed_package"] = None
    manifest["updated"] = _now()
    _save_json(backup / MANIFEST_NAME, manifest)
    _save_json(run_dir / "verified.json", {
        "mode": "restore", "time": _now(), "package": str(zip_path), "game": str(game),
        "backup": str(backup), "changed": changed, "files": after,
    })
    shutil.rmtree(stage, ignore_errors=True)
    shutil.rmtree(rollback, ignore_errors=True)
    return {
        "mode": "restore", "package": str(zip_path), "game": str(game), "backup": str(backup),
        "files": len(rels), "changed": changed, "already_restored": False, "log": str(run_dir / "verified.json"),
    }


# --------------------------------------------------------------------------- CLI
def _print_human(report: dict) -> None:
    mode = report.get("mode")
    if mode == "status":
        print(f"package : {report['package']}")
        print(f"game    : {report['game']}")
        print(f"backup  : {report['backup']} ({'present' if report['has_backup'] else 'not created yet'})")
        print(f"matches package : {report['matches_package']}/{report['files']}")
        if report["matches_original"] is not None:
            print(f"matches original: {report['matches_original']}/{report['files']}")
        if report["other"]:
            print(f"other/unknown   : {len(report['other'])} ({', '.join(Path(p).name for p in report['other'][:6])})")
        print(f"running processes: {', '.join(report['running']) if report['running'] else 'none'}")
        return
    if mode == "install":
        if report.get("already_installed"):
            print(f"already installed ({report['files']} files match the package)")
        else:
            print(f"installed: {len(report['changed'])}/{report['files']} files replaced, verified")
        print(f"backup/log: {report.get('log') or report['backup']}")
        return
    if mode == "restore":
        if report.get("already_restored"):
            print("already restored (all files match the backup baseline)")
        else:
            print(f"restored: {len(report['changed'])}/{report['files']} files put back, verified")
        print(f"backup/log: {report.get('log') or report['backup']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m toolkit.re6.deploy",
        description="Deploy / restore any RE6 (PC/DX9) mod zip with a <Top>/nativePC/arc/DX9/ layout.",
    )
    parser.add_argument("package", help="mod zip with a single top-level directory")
    parser.add_argument("mode", nargs="?", default="status", choices=["status", "install", "restore"])
    parser.add_argument("--game", default=os.environ.get("RE6_GAME_DIR"),
                        help="RE6 game root (contains BH6.exe and nativePC/); default: $RE6_GAME_DIR")
    parser.add_argument("--backup", default=None,
                        help="backup folder (default: <package dir>/backup_<zip stem>)")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    if not args.game:
        parser.error("--game is required (or set RE6_GAME_DIR)")
    try:
        if args.mode == "status":
            report = package_status(args.package, args.game, args.backup)
        elif args.mode == "install":
            report = install_package(args.package, args.game, args.backup)
        else:
            report = restore_package(args.package, args.game, args.backup)
    except (DeployError, FileNotFoundError, zipfile.BadZipFile) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_human(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
