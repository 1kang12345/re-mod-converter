"""Tests for the generic RE6 deployer/restorer (toolkit.re6.deploy).

Run from the repository root:

    python -m unittest discover -s toolkit/tests -t .
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from toolkit.re6 import deploy  # noqa: E402

REL = "nativePC/arc/DX9"


def make_zip(path: Path, top: str, files: dict, extra_entries: dict | None = None) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{top}/modinfo.ini", "name=Test Mod\n")
        z.writestr(f"{top}/Readme.txt", "readme\n")
        for rel, content in files.items():
            z.writestr(f"{top}/{rel}", content)
        for name, content in (extra_entries or {}).items():
            z.writestr(name, content)


class Re6DeployTests(unittest.TestCase):
    def setUp(self):
        proc_patch = mock.patch.object(deploy, "running_processes", return_value=[])
        proc_patch.start()
        self.addCleanup(proc_patch.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.game = self.root / "game"
        dx = self.game / REL
        dx.mkdir(parents=True)
        (self.game / "BH6.exe").write_bytes(b"MZ")
        (dx / "uPl05TestA.arc").write_bytes(b"original-A")
        (dx / "uPl05TestB.arc").write_bytes(b"original-B")
        self.zip1 = self.root / "TestMod_v1.zip"
        make_zip(self.zip1, "TestMod", {
            f"{REL}/uPl05TestA.arc": b"v1-A",
            f"{REL}/uPl05TestB.arc": b"v1-B",
        })
        self.zip2 = self.root / "TestMod_v2.zip"
        make_zip(self.zip2, "TestMod", {
            f"{REL}/uPl05TestA.arc": b"v2-A",
            f"{REL}/uPl05TestB.arc": b"v2-B",
        })
        self.backup = self.root / "backup_TestMod"

    def tearDown(self):
        self.tmp.cleanup()

    def game_read(self, name: str) -> bytes:
        return (self.game / REL / name).read_bytes()

    # ---- list_package -------------------------------------------------------
    def test_list_package_reads_only_runtime_files(self):
        top, files = deploy.list_package(self.zip1)
        self.assertEqual(top, "TestMod")
        self.assertEqual(sorted(files), [f"{REL}/uPl05TestA.arc", f"{REL}/uPl05TestB.arc"])
        self.assertTrue(all(len(v["sha256"]) == 64 for v in files.values()))

    def test_list_package_rejects_multiple_top_dirs(self):
        bad = self.root / "bad_two_tops.zip"
        make_zip(bad, "TopA", {f"{REL}/a.arc": b"a"})
        with zipfile.ZipFile(bad, "a") as z:
            z.writestr("TopB/nativePC/arc/DX9/b.arc", b"b")
        with self.assertRaises(deploy.DeployError):
            deploy.list_package(bad)

    def test_list_package_rejects_missing_runtime_files(self):
        bad = self.root / "bad_no_runtime.zip"
        make_zip(bad, "Top", {"Readme2.txt": b"x"})
        with self.assertRaises(deploy.DeployError):
            deploy.list_package(bad)

    # ---- status -------------------------------------------------------------
    def test_status_before_install(self):
        r = deploy.package_status(self.zip1, self.game, self.backup)
        self.assertEqual(r["files"], 2)
        self.assertEqual(r["matches_package"], 0)
        self.assertIsNone(r["matches_original"])
        self.assertFalse(r["has_backup"])
        self.assertEqual(len(r["other"]), 2)

    # ---- install / restore --------------------------------------------------
    def test_install_verify_and_restore(self):
        r = deploy.install_package(self.zip1, self.game, self.backup)
        self.assertFalse(r["already_installed"])
        self.assertEqual(sorted(r["changed"]), [f"{REL}/uPl05TestA.arc", f"{REL}/uPl05TestB.arc"])
        self.assertEqual(self.game_read("uPl05TestA.arc"), b"v1-A")
        self.assertEqual(self.game_read("uPl05TestB.arc"), b"v1-B")
        self.assertTrue((self.backup / "manifest.json").is_file())
        self.assertEqual(
            (self.backup / "original" / REL / "uPl05TestA.arc").read_bytes(), b"original-A"
        )
        st = deploy.package_status(self.zip1, self.game, self.backup)
        self.assertEqual(st["matches_package"], 2)
        self.assertEqual(st["matches_original"], 0)

        # installing the same package again is a no-op
        r2 = deploy.install_package(self.zip1, self.game, self.backup)
        self.assertTrue(r2["already_installed"])
        self.assertEqual(r2["changed"], [])

        # restore puts the original bytes back
        rr = deploy.restore_package(self.zip1, self.game, self.backup)
        self.assertEqual(len(rr["changed"]), 2)
        self.assertEqual(self.game_read("uPl05TestA.arc"), b"original-A")
        self.assertEqual(self.game_read("uPl05TestB.arc"), b"original-B")
        st2 = deploy.package_status(self.zip1, self.game, self.backup)
        self.assertEqual(st2["matches_original"], 2)
        self.assertEqual(st2["matches_package"], 0)

    def test_switch_package_then_restore_to_original(self):
        deploy.install_package(self.zip1, self.game, self.backup)
        deploy.install_package(self.zip2, self.game, self.backup)
        self.assertEqual(self.game_read("uPl05TestA.arc"), b"v2-A")
        deploy.restore_package(self.zip2, self.game, self.backup)
        self.assertEqual(self.game_read("uPl05TestA.arc"), b"original-A")
        self.assertEqual(self.game_read("uPl05TestB.arc"), b"original-B")

    def test_install_creates_new_file_and_restore_removes_it(self):
        zip3 = self.root / "TestMod_v3.zip"
        make_zip(zip3, "TestMod", {
            f"{REL}/uPl05TestA.arc": b"v3-A",
            f"{REL}/uPl05TestB.arc": b"v3-B",
            f"{REL}/uPl05TestNew.arc": b"v3-new",
        })
        deploy.install_package(zip3, self.game, self.backup)
        self.assertEqual(self.game_read("uPl05TestNew.arc"), b"v3-new")
        deploy.restore_package(zip3, self.game, self.backup)
        self.assertFalse((self.game / REL / "uPl05TestNew.arc").exists())
        self.assertEqual(self.game_read("uPl05TestA.arc"), b"original-A")

    # ---- safety refusals ----------------------------------------------------
    def test_refuses_unknown_state_after_install(self):
        deploy.install_package(self.zip1, self.game, self.backup)
        target = self.game / REL / "uPl05TestA.arc"
        target.write_bytes(b"someone-else")
        with self.assertRaises(deploy.DeployError):
            deploy.install_package(self.zip2, self.game, self.backup)
        self.assertEqual(target.read_bytes(), b"someone-else")
        self.assertEqual(self.game_read("uPl05TestB.arc"), b"v1-B")

    def test_restore_refuses_unknown_state(self):
        deploy.install_package(self.zip1, self.game, self.backup)
        (self.game / REL / "uPl05TestA.arc").write_bytes(b"someone-else")
        with self.assertRaises(deploy.DeployError):
            deploy.restore_package(self.zip1, self.game, self.backup)
        self.assertEqual(self.game_read("uPl05TestA.arc"), b"someone-else")

    def test_refuses_when_game_process_is_running(self):
        with mock.patch.object(deploy, "running_processes", return_value=[{"name": "bh6.exe", "pid": 1}]):
            with self.assertRaises(deploy.DeployError):
                deploy.install_package(self.zip1, self.game, self.backup)
        self.assertEqual(self.game_read("uPl05TestA.arc"), b"original-A")

    def test_rejects_directory_without_nativepc(self):
        with self.assertRaises(deploy.DeployError):
            deploy.package_status(self.zip1, self.root, self.backup)

    # ---- rollback -----------------------------------------------------------
    def test_rollback_when_a_replace_fails(self):
        real_move = deploy._atomic_move

        def flaky(src, dst):
            if Path(dst).name == "uPl05TestB.arc":
                raise OSError("simulated disk error")
            return real_move(src, dst)

        with mock.patch.object(deploy, "_atomic_move", side_effect=flaky):
            with self.assertRaises(OSError):
                deploy.install_package(self.zip1, self.game, self.backup)
        # first file was replaced, then rolled back
        self.assertEqual(self.game_read("uPl05TestA.arc"), b"original-A")
        self.assertEqual(self.game_read("uPl05TestB.arc"), b"original-B")

    # ---- CLI ----------------------------------------------------------------
    def test_cli_status_json(self):
        proc = subprocess.run(
            [sys.executable, "-m", "toolkit.re6.deploy", str(self.zip1), "status",
             "--game", str(self.game), "--backup", str(self.backup), "--json"],
            cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "status")
        self.assertEqual(data["files"], 2)


if __name__ == "__main__":
    unittest.main()
