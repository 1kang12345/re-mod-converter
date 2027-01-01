"""RE6 Warfarin RC1 only. No arguments means a read-only check."""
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
PACKAGE = ROOT / "dist/Warfarin_Sherry_RE6_v0.1_RC1.zip"
ZIP_HASH = "70cf4e7ecaffb8e9accb1490a508f3bd6a7290ba2bcbb47cddc5a541208b6206"
MANIFEST_HASH = "3e8b3a5930056e48013ef0d6196b749ccdb586dd7fbfa8738c1a2433b6a703d9"
BACKUP = ROOT / "backup_before_RC1"
ORIGINALS = BACKUP / REL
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


def stopped():
    running = [p.info for p in psutil.process_iter(["name", "pid"])
               if (p.info["name"] or "").lower() in {"bh6.exe", "re6.exe", "modmanager.exe"}]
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
    manifest = ROOT / "reports/manifest.json" if mode == "install" or not BACKUP.exists() else BACKUP / "manifest.json"
    require(digest(manifest) == MANIFEST_HASH, "Manifest differs from verified build")
    records = json.loads(manifest.read_text("utf-8"))
    require(set(records) == NAMES and len(NAMES) == 29, "Unexpected list of files")
    old = {k: v["local_game"] for k, v in records.items()}
    new = {k: v["candidate"] for k, v in records.items()}
    before = inventory(DEST)
    if mode == "status":
        print("Game matches RC1:", sum(before[k] == new[k] for k in NAMES))
        print("Game matches baseline:", sum(before[k] == old[k] for k in NAMES))
        if BACKUP.exists():
            require(inventory(ORIGINALS) == old, "Backup verification failed")
            print("Backup verified: 29/29", ORIGINALS)
        return
    stopped()
    restoring = mode == "restore"
    expected, desired = (new, old) if restoring else (old, new)
    require(all(before[k] in (old[k], new[k]) for k in NAMES), "Unknown game changes. No files replaced.")
    if before == desired:
        print("Already in requested state.")
        return
    if not restoring:
        require(before == old and not BACKUP.exists(), "Expected unmodified installation and a new backup location")
        require(digest(PACKAGE) == ZIP_HASH, "Package hash mismatch")
        BACKUP.mkdir()
        ORIGINALS.mkdir(parents=True)
        shutil.copy2(manifest, BACKUP / "manifest.json")
        for name in sorted(NAMES):
            shutil.copy2(DEST / name, ORIGINALS / name)
    require(inventory(ORIGINALS) == old, "Backup verification failed")
    print("Verified backup", ORIGINALS, sum((ORIGINALS / k).stat().st_size for k in NAMES), flush=True)
    stamp = datetime.now().astimezone()
    run = BACKUP / (mode + stamp.strftime("_%Y%m%d_%H%M%S_%f"))
    run.mkdir()
    stage = run / "stage"
    stage.mkdir()
    if restoring:
        for name in NAMES:
            shutil.copy2(ORIGINALS / name, stage / name)
    else:
        with zipfile.ZipFile(PACKAGE) as z:
            prefix = PACKAGE.stem + "/" + REL.as_posix() + "/"
            require(len(z.namelist()) == 31 and {prefix + k for k in NAMES} <= set(z.namelist()), "ZIP layout mismatch")
            for name in NAMES:
                with z.open(prefix + name) as src, (stage / name).open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())
    require(inventory(stage) == desired and inventory(DEST) == before, "Preflight mismatch")
    save(run / "before.json", before)
    changed = []
    try:
        for name in sorted(NAMES, key=lambda n: (n == "MenuJake.arc", n)):
            if before[name] == desired[name]:
                continue
            target = DEST / name
            require(digest(target) == expected[name], f"Changed since backup: {target}")
            stopped()
            os.replace(stage / name, target)
            changed.append(name)
        after = inventory(DEST)
        require(after == desired and inventory(ORIGINALS) == old, "Post-install mismatch")
    except BaseException:
        for name in reversed(changed):
            stopped()
            target = DEST / name
            require(digest(target) == desired[name], f"Unexpected change during rollback: {name}")
            temp = stage / name
            if restoring:
                require(digest(PACKAGE) == ZIP_HASH, "RC1 needed for restore rollback")
                with zipfile.ZipFile(PACKAGE) as z:
                    temp.write_bytes(z.read(f"{PACKAGE.stem}/{REL.as_posix()}/{name}"))
            else:
                shutil.copy2(ORIGINALS / name, temp)
            require(digest(temp) == before[name], "Invalid rollback data")
            os.replace(temp, target)
        require(inventory(DEST) == before, "Rollback verification failed")
        raise
    report = {"mode": mode, "time": stamp.isoformat(), "game": str(DEST), "backup": str(ORIGINALS),
              "zip_sha256": ZIP_HASH, "changed": changed, "verified": len(after), "sha256": after}
    save(run / "verified.json", report)
    print(mode, "verified 29/29", run / "verified.json")


if __name__ == "__main__":
    main()
