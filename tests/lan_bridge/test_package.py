import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "lan_bridge"))
from package import FILES, build_package


class PackageTests(unittest.TestCase):
    def test_connected_cli_help_runs_from_extracted_package_only(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "prototype.zip"
            dest = Path(directory) / "extracted"
            build_package(output, root)
            with zipfile.ZipFile(output) as archive:
                archive.extractall(dest)
            for name in ("observe_invitation", "connected_listing", "connected_control", "connected_party",
                         "connected_pc", "party_codec"):
                with self.subTest(module=name):
                    proc = subprocess.run(
                        [sys.executable, "-B", "-E", "-s", "-S", "-m", f"tools.lan_bridge.{name}", "--help"],
                        cwd=dest, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertIn(b"--help", proc.stdout)

    def test_extracted_party_tools_work_without_the_checkout_or_sync(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root) as directory:
            dest = Path(directory)
            output = dest / "prototype.zip"
            build_package(output, root)
            with zipfile.ZipFile(output) as archive:
                archive.extractall(dest)
            menu = Path("tools/lan_bridge/lan_menu")
            for name in ("Kino-Party.cmd", "Kino-PC.cmd", "tools/Start-KinoSessionNetwork.ps1", menu / "select_host.cmd",
                         menu / "host_transport.py",
                         "tests/lan_bridge/test_native_selector.py", "tests/lan_bridge/test_select_host.py",
                         "tests/lan_bridge/test_console_party.py"):
                self.assertTrue((dest / name).is_file(), name)
            for name in ("sync.cmd", "pair.cmd", "send.cmd", "setup_guest.py", "receive_log.py"):
                self.assertFalse((dest / menu / name).exists(), name)
            for args in (("select_host.py", "--help"), ("run.py", "--pack-portable", "portable.zip"),
                         ("run.py", "--pack-portable", "counter.zip", "--with-counter"),
                         ("run.py", "--pack-portable", "lobby.zip", "--from-lobby")):
                proc = subprocess.run([sys.executable, "-B", "-E", "-s", menu / args[0], *args[1:]],
                                      cwd=dest, capture_output=True, timeout=20)
                self.assertEqual(proc.returncode, 0, proc.stderr)
            with zipfile.ZipFile(dest / "counter.zip") as counter:
                self.assertIn("Kino-Compteur.cmd", counter.namelist())
                self.assertNotIn("Kino-Sync.cmd", counter.namelist())
            with zipfile.ZipFile(dest / "portable.zip") as portable:
                self.assertCountEqual(portable.namelist(),
                                      ["Kino-Portable.cmd", "Kino-Journal.cmd", "description.txt", "mod.ff"])
                with zipfile.ZipFile(dest / "lobby.zip") as lobby:
                    self.assertEqual(portable.namelist(), lobby.namelist())
                    self.assertEqual(portable.read("mod.ff"), lobby.read("mod.ff"))
                    self.assertNotIn(b"::CFG zrread.cfg ", portable.read("Kino-Portable.cmd"))
                    self.assertIn(b"::CFG zrread.cfg ", lobby.read("Kino-Portable.cmd"))

    def test_archive_uses_explicit_allowlist_and_preserves_every_file(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root) as directory:
            output = Path(directory) / "prototype.zip"
            digest = build_package(output, root)
            self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), digest)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(set(FILES), set(archive.namelist()))
                self.assertNotIn("src/zombie_resume.gsc", archive.namelist())
                for name in FILES:
                    self.assertEqual((root / name).read_bytes(), archive.read(name))
            with self.assertRaises(FileExistsError):
                build_package(output, root)
            self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), digest)

    def test_missing_sources_fail_before_creating_archive(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root) as directory:
            output = Path(directory) / "prototype.zip"
            with self.assertRaises(ValueError):
                build_package(output, directory)
            self.assertFalse(output.exists())

    def test_allowlisted_path_cannot_redirect_to_a_private_file_in_the_project(self):
        root = Path(__file__).resolve().parents[2]
        original = Path.resolve
        with tempfile.TemporaryDirectory(dir=root) as directory:
            output = Path(directory) / "prototype.zip"

            def resolve(path):
                if path == root / "LICENSE":
                    return root / ".lan-bridge-local" / "private.log"
                return original(path)

            with patch.object(Path, "resolve", resolve), self.assertRaises(ValueError):
                build_package(output, root)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
