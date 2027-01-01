"""RE6 Warfarin RC2 installer/restorer. No arguments means a read-only status check."""
import argparse
import hashlib
import json
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent
GAME = Path(r"D:\Steam\steamapps\common\Resident Evil 6")
REL = Path("nativePC/arc/DX9")
DEST = GAME / REL

BACKUP = ROOT / "backup_before_RC1"
ORIGINALS = BACKUP / REL
RC1_MANIFEST = BACKUP / "manifest.json"
RC1_MANIFEST_HASH = "3e8b3a5930056e48013ef0d6196b749ccdb586dd7fbfa8738c1a2433b6a703d9"

RC2_PACKAGE = ROOT / "quality_rc2/dist/Warfarin_Sherry_RE6_v0.2_RC2.zip"
RC2_ZIP_HASH = "350b9f40944e7a5d41543179c3be120f1831908c4235cecf08ab91030f9f989a"
RC2_MANIFEST = ROOT / "quality_rc2/reports/manifest.json"
RC2_MANIFEST_HASH = "bc16f6ea298761b27f70f36b3fb4e606e563a123ae8029449e4ccafb74a6594f"

NAMES = {"MenuJake.arc"}
for slot in ("Asia", "Europe", "Monitor", "Snow"):
    for part in ("", "Head", "AcHead", "HandLeft", "HandRight"):
        NAMES.add(f"uPl05{part}Sherry{slot}.arc")
NAMES.update(f"uPlTex{series}_{n}.arc" for series in ("0500", "0520") for n in range(4))


def require(condition, msg):
    if not condition:
        raise RuntimeError(msg)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def running_processes():
    return [
        p.info
        for p in psutil.process_iter(["name", "pid"])
        if (p.info["name"] or "").lower() in {"bh6.exe", "re6.exe", "modmanager.exe"}
    ]


def stopped():
    running = running_processes()
    require(not running, f"Exit game and manager first: {running}")


def inventory(folder):
    require(folder.resolve(strict=True) == folder, f"Unexpected redirected folder: {folder}")
    result = {}
    for name in sorted(NAMES):
        file = folder / name
        require(file.is_file() and file.resolve() == file, f"Not a regular file: {file}")
        result[name] = digest(file)
    return result


def save(path, data):
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, indent=2, ensure_ascii=False)
        output.flush()
        os.fsync(output.fileno())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("status", "install", "restore"), nargs="?", default="status")
    mode = parser.parse_args().mode

    require((GAME / "BH6.exe").is_file(), "Game not found")
    require(RC1_MANIFEST.is_file() and digest(RC1_MANIFEST) == RC1_MANIFEST_HASH, "Baseline/RC1 manifest mismatch")
    require(RC2_MANIFEST.is_file() and digest(RC2_MANIFEST) == RC2_MANIFEST_HASH, "RC2 manifest mismatch")

    rc1_records = json.loads(RC1_MANIFEST.read_text("utf-8"))
    rc2_records = json.loads(RC2_MANIFEST.read_text("utf-8"))
    require(set(rc1_records) == NAMES and set(rc2_records) == NAMES and len(NAMES) == 29, "Unexpected file list")

    baseline = {k: v["local_game"] for k, v in rc1_records.items()}
    rc1 = {k: v["candidate"] for k, v in rc1_records.items()}
    rc2 = {k: v["candidate"] for k, v in rc2_records.items()}

    before = inventory(DEST)
    require(ORIGINALS.is_dir() and inventory(ORIGINALS) == baseline, "Original baseline backup verification failed")

    if mode == "status":
        print("Game matches RC2:", sum(before[k] == rc2[k] for k in NAMES))
        print("Game matches RC1:", sum(before[k] == rc1[k] for k in NAMES))
        print("Game matches baseline:", sum(before[k] == baseline[k] for k in NAMES))
        print("Backup verified: 29/29", ORIGINALS)
        procs = running_processes()
        print("Running processes:", procs if procs else "none")
        return

    stopped()
    restoring = mode == "restore"
    desired = baseline if restoring else rc2

    known_states = {k: {baseline[k], rc1[k], rc2[k]} for k in NAMES}
    unknown = [k for k in sorted(NAMES) if before[k] not in known_states[k]]
    require(not unknown, f"Unknown game changes in {unknown}. No files replaced.")

    if before == desired:
        print("Already in requested state.")
        return

    if not restoring:
        require(RC2_PACKAGE.is_file() and digest(RC2_PACKAGE) == RC2_ZIP_HASH, "RC2 package hash mismatch")

    stamp = datetime.now().astimezone()
    run = BACKUP / (f"{mode}_rc2_" + stamp.strftime("%Y%m%d_%H%M%S_%f"))
    run.mkdir()
    stage = run / "stage"
    stage.mkdir()
    rollback_cache = run / "rollback_cache"
    rollback_cache.mkdir()

    to_change = [n for n in sorted(NAMES, key=lambda n: (n == "MenuJake.arc", n)) if before[n] != desired[n]]
    for name in to_change:
        shutil.copy2(DEST / name, rollback_cache / name)
        require(digest(rollback_cache / name) == before[name], f"Rollback snapshot mismatch: {name}")

    if restoring:
        for name in to_change:
            shutil.copy2(ORIGINALS / name, stage / name)
    else:
        with zipfile.ZipFile(RC2_PACKAGE) as z:
            prefix = RC2_PACKAGE.stem + "/" + REL.as_posix() + "/"
            require(len(z.namelist()) == 31 and {prefix + k for k in NAMES} <= set(z.namelist()), "ZIP layout mismatch")
            for name in to_change:
                with z.open(prefix + name) as src, (stage / name).open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())

    for name in to_change:
        require(digest(stage / name) == desired[name], f"Staged hash mismatch: {name}")
    require(inventory(DEST) == before, "Game directory changed during preflight")

    save(run / "before.json", before)
    changed = []
    try:
        for name in to_change:
            target = DEST / name
            require(digest(target) == before[name], f"Changed since preflight: {target}")
            stopped()
            os.replace(stage / name, target)
            changed.append(name)
        after = inventory(DEST)
        require(after == desired and inventory(ORIGINALS) == baseline, "Post-install verification mismatch")
    except BaseException:
        for name in reversed(changed):
            stopped()
            target = DEST / name
            shutil.copy2(rollback_cache / name, stage / name)
            os.replace(stage / name, target)
        require(inventory(DEST) == before, "Rollback verification failed")
        raise

    # Clean up temporary rollback copies after verified success so backup stays compact
    shutil.rmtree(rollback_cache, ignore_errors=True)
    shutil.rmtree(stage, ignore_errors=True)

    report = {
        "mode": mode,
        "version": "baseline" if restoring else "RC2",
        "time": stamp.isoformat(),
        "game": str(DEST),
        "backup": str(ORIGINALS),
        "zip_sha256": None if restoring else RC2_ZIP_HASH,
        "changed": changed,
        "verified": len(after),
        "sha256": after,
    }
    save(run / "verified.json", report)
    print(f"{mode} verified 29/29 (replaced {len(changed)} files):", changed)
    print("Audit log:", run / "verified.json")


if __name__ == "__main__":
    main()
