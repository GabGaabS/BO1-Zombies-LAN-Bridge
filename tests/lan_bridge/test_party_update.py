"""Reversible party menu migration on synthetic installations only."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools.lan_bridge.lan_menu import portable, run


OLD = b"old" * 512
NEW = b"IWffu100\xd9\x01\x00\x00" + b"test" * 400
DESC = (portable.HERE / "description.txt").read_bytes()


class PartyUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.local = self.root / "fake"
        self.storage = self.local / "Plutonium/storage/t5"
        self.menu = self.storage / run.PARTY
        self.menu.mkdir(parents=True)
        self.ff = self.menu / "mod.ff"
        self.ff.write_bytes(OLD)
        self.description = self.menu / "description.txt"
        self.description.write_bytes(DESC)

    def backups(self):
        return list(self.storage.glob("t5zr_party-backup-*/mod.ff"))

    def test_pins_match_and_fit_synchronised_pack(self):
        path = self.root / "pack.zip"
        portable.build_pack(path, NEW, *run.profile_files(party=True), sync=b"offline")
        with ZipFile(path) as archive:
            launcher = archive.read("Kino-Portable.cmd")
        self.assertEqual(run.PARTY_V2_SHA256, "15c8d27a9ee3e9cad0b7ac05f6dceaa0637214a9306fad9ffc104bf4f4e1b2be")
        self.assertIn(run.PARTY_V2_SHA256.encode(), launcher)
        self.assertLess(len(launcher.split(b"exit /b 0")[0]), 8191)
        # A same-size file with a different digest is not a migration candidate.
        with self.assertRaises(ValueError):
            run.ensure_menu(self.menu, True, party=True)
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.ff.read_bytes(), OLD)

    def test_desktop_migrates_once_only_after_all_checks(self):
        with patch.object(run, "PARTY_V2_SHA256", sha256(OLD).hexdigest()), \
                patch.object(run.build, "build", return_value=NEW), redirect_stdout(StringIO()):
            for install, party in ((True, False), (False, True)):
                with self.assertRaises(ValueError):
                    run.ensure_menu(self.menu, install, party=party)
            self.description.write_bytes(b"custom")
            with self.assertRaises(ValueError):
                run.ensure_menu(self.menu, True, party=True)
            self.description.write_bytes(DESC)
            extra = self.menu / "custom.cfg"
            extra.touch()
            with self.assertRaises(ValueError):
                run.ensure_menu(self.menu, True, party=True)
            self.assertEqual(self.ff.read_bytes(), OLD)
            self.assertEqual(self.backups(), [])
            extra.unlink()
            run.ensure_menu(self.menu, True, party=True)
            run.ensure_menu(self.menu, True, party=True)
            run.ensure_menu(self.menu, False, party=True)
        self.assert_success()

    def assert_success(self):
        self.assertEqual(self.ff.read_bytes(), NEW)
        self.assertEqual(self.description.read_bytes(), DESC)
        self.assertEqual(len(tuple(self.menu.iterdir())), 2)
        self.assertEqual([backup.read_bytes() for backup in self.backups()], [OLD])

    @unittest.skipUnless(os.name == "nt", "CMD and Windows PowerShell required")
    def test_portable_installer_only_with_no_game_or_sync_code(self):
        exe = self.local / "Plutonium/bin/plutonium-bootstrapper-win32.exe"
        exe.parent.mkdir()
        exe.touch()
        bundle = self.root / "pack.zip"
        portable.build_pack(bundle, NEW, *run.profile_files(party=True), sync=b"offline")
        with ZipFile(bundle) as archive:
            archive.extractall(self.root)
        cmd = self.root / "Kino-Portable.cmd"
        body = cmd.read_bytes()
        # Cut before the game arguments and preserve only the inert config records.
        before, sep, after = body.partition(b'  "$q=[char]34;"')
        self.assertTrue(sep)
        before = before.replace(run.PARTY_V2_SHA256.encode(), sha256(OLD).hexdigest().encode())
        before = before.replace(b"if(!$check -and ", b"if($false -and ")
        cmd.write_bytes(before + b'  "exit 0"\r\nexit /b %errorlevel%\r\n' + after[after.index(b"::CFG "):])
        self.assertNotIn(b"Start-Process", cmd.read_bytes())

        def verify(success, *args):
            result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", cmd.name, *args],
                                    cwd=self.root, env={**os.environ, "LOCALAPPDATA": str(self.local)},
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
            self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

        verify(False, "--check")
        self.description.write_bytes(b"custom")
        verify(False)
        self.description.write_bytes(DESC)
        extra = self.menu / "custom.cfg"
        extra.touch()
        verify(False)
        extra.unlink()
        self.assertEqual(self.ff.read_bytes(), OLD)
        self.assertEqual(self.backups(), [])
        verify(True)
        verify(True)
        self.assert_success()
