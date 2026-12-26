"""Private pack tests. No connection to the Debian machine or the Windows game."""

import base64
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools.lan_bridge.lan_menu import build, run, setup_guest


KEY = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00 " + b"a" * 32).decode()
PUBLIC = f"ssh-ed25519 {KEY} kino-log-upload"


class UploadTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "CMD and Windows PowerShell required")
    def test_local_counter_ignores_private_text_previous_search_and_partial_result(self):
        source = setup_guest.HERE / "Kino-Compteur.cmd"
        with tempfile.TemporaryDirectory() as temp:
            local = Path(temp)
            script = source.read_text("ascii")
            for token in ("ssh", "Start-Process", "Kino-Sync", "WriteAllBytes"):
                self.assertNotIn(token, script)
            (local / source.name).write_text(script, encoding="ascii")
            log = local / "T5ZR-Kino" / ("party_" + "a"*32) / "mods/t5zr_party/console.log"
            log.parent.mkdir(parents=True)

            def read(data):
                log.write_bytes(data)
                result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", source.name],
                                        env={**os.environ, "LOCALAPPDATA": temp}, cwd=local,
                                        input=b"\r\n", capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn(b"PRIVATE", result.stdout)
                self.assertEqual(log.read_bytes(), data)
                return result.stdout

            start = b"execing zrscan.cfg from disk\r\n"
            record = start + b"PRIVATE\n^71 servers listed in browser with 1 players.\r\n"
            self.assertIn(b"Serveurs = 1    Joueurs = 1", read(record))
            incomplete = record + start + b"0 servers listed in browser with 0 players."
            self.assertIn(b"Aucune recherche", read(incomplete))
            end = b"\n1 servers not listed (filtered out by game browser settings)\n"
            self.assertIn(b"Serveurs = 0    Joueurs = 0    Filtres = 1", read(incomplete + end))
            reopen = b"execing zrlist.cfg from disk\r\n" * 2
            previous = read(incomplete + end + reopen + b"1 servers listed in browser with 1 players.\n")
            self.assertIn(b"Derniere recherche avant le retour au menu", previous)
            self.assertIn(b"Serveurs = 0    Joueurs = 0    Filtres = 1", previous)
            self.assertNotIn(b"Serveurs = 1", previous)
            self.assertNotIn(b"Derniere recherche avant", read(record + reopen + record))
            self.assertNotIn(b"Serveurs = 1", read(record + reopen + b"----- FS_Startup -----\n"))

    def test_only_dedicated_public_line_is_accepted(self):
        self.assertEqual(setup_guest.key_blob(PUBLIC), KEY)
        for line in (PUBLIC + "\n" + PUBLIC, PUBLIC.replace("kino-log-upload", "admin"),
                     PUBLIC.replace(KEY, "A" * len(KEY)), PUBLIC.replace("ssh-ed25519", "ssh-rsa"),
                     "restrict " + PUBLIC, PUBLIC + "; exit", ""):
            with self.subTest(line=line), self.assertRaises(ValueError):
                setup_guest.key_blob(line)

    def test_server_must_already_be_trusted(self):
        with patch.object(setup_guest, "destination", return_value=("192.0.2.3", "known_hosts")):
            for keys in ("", (f"192.0.2.3 ssh-ed25519 {KEY}\n" * 2)):
                with patch.object(subprocess, "check_output", return_value=keys):
                    with self.assertRaises(ValueError):
                        setup_guest.private_sync()

    def private_pack(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        archive = self.root / "private.zip"
        with patch.object(setup_guest, "destination", return_value=("192.0.2.3", "known_hosts")), \
                patch.object(subprocess, "check_output", return_value=f"192.0.2.3 ssh-ed25519 {KEY}\n"):
            setup_guest.pack(archive)
        return archive

    def test_private_pack_pins_host_and_monitors_only_launched_profile(self):
        with ZipFile(self.private_pack()) as archive:
            self.assertCountEqual(archive.namelist(), [
                "Kino-Associer.cmd", "Kino-Portable.cmd", "Kino-Sync.cmd", "Kino-Envoyer.cmd",
                "Kino-Journal.cmd", "Kino-Compteur.cmd", "mod.ff", "description.txt"])
            self.assertIn(b"Derniere recherche avant le retour au menu", archive.read("Kino-Compteur.cmd"))
            self.assertEqual(archive.read("mod.ff"), build.build(party=True))
            for name in archive.namelist():
                raw = archive.read(name)
                self.assertNotIn(b"PRIVATE KEY", raw)
                if name.endswith(".cmd"):
                    self.assertLess(max(map(len, raw.replace(b"^\r\n", b"").splitlines())), 8191)
            sync = archive.read("Kino-Sync.cmd")
            for required in (b"StrictHostKeyChecking=yes", b"HostKeyAlias=kino-debian",
                             b"IdentitiesOnly=yes", b"IdentityAgent=none", b"BatchMode=yes",
                             b"GlobalKnownHostsFile=none", b"t5zr@192.0.2.3", KEY.encode(),
                             b"console.log", b"ReparsePoint", b"WaitForExit(10000)"):
                self.assertIn(required, sync)
            cmd = archive.read("Kino-Portable.cmd")
            self.assertIn(hashlib.sha256(sync).hexdigest().encode(), cmd)
            self.assertIn(b"--session ([IO.Path]::GetFileName($homeTest)) $child.Id", cmd)
            self.assertLess(cmd.index(b"if($check)"), cmd.index(b"$sync=Join-Path"))
            self.assertNotIn(b"Kino-Sync", archive.read("Kino-Journal.cmd"))

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell required")
    def test_guest_displays_only_complete_new_counts_without_exposing_log_lines(self):
        body = (setup_guest.HERE / "sync.cmd").read_text("ascii")
        code = body[body.index('  "function Show-KinoBrowser'):].split('  "try{"', 1)[0]
        script = " ".join(line.strip()[1:-3] for line in code.splitlines())
        script += """
        $ErrorActionPreference='Stop'
        $offset=0
        $a="PRIVATE 99 servers listed in browser with 99 players.\n^31 servers listed in browser with "
        Show-KinoBrowser ([Text.Encoding]::ASCII.GetBytes($a))
        $a+="1 players.^7\n"
        Show-KinoBrowser ([Text.Encoding]::ASCII.GetBytes($a))
        Show-KinoBrowser ([Text.Encoding]::ASCII.GetBytes($a))
        $a+="1 servers not listed (filtered out by game browser settings)\n"
        Show-KinoBrowser ([Text.Encoding]::ASCII.GetBytes($a))
        Show-KinoBrowser ([Text.Encoding]::ASCII.GetBytes("0 servers listed in browser with 0 players.\n"))
        """
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode("ascii").splitlines(), [
            "LAN    Serveurs = 1    Joueurs = 1", "LAN    Serveurs filtres = 1",
            "LAN    Serveurs = 0    Joueurs = 0", "Ne rejoins aucun salon."])

    @unittest.skipUnless(os.name == "nt", "CMD and Windows PowerShell required")
    def test_setup_without_game_and_missing_key_block(self):
        with ZipFile(self.private_pack()) as archive:
            archive.extractall(self.root)
        local = self.root / "fixture"
        exe = local / "Plutonium/bin/plutonium-bootstrapper-win32.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()

        def invoke(*args):
            return subprocess.run([os.environ["COMSPEC"], "/d", "/c", *args], env={
                **os.environ, "LOCALAPPDATA": str(local)}, cwd=self.root, timeout=20,
                stdin=subprocess.DEVNULL, capture_output=True)

        self.assertEqual(invoke("Kino-Portable.cmd", "--check").returncode, 0)
        self.assertEqual((local / "Plutonium/storage/t5" / run.PARTY / "mod.ff").read_bytes(),
                         build.build(party=True))
        self.assertFalse((local / "T5ZR-Kino/ssh-upload").exists())
        self.assertEqual(invoke("Kino-Sync.cmd").returncode, 1)
        self.assertFalse((local / "T5ZR-Kino/ssh-upload").exists())

        for _ in range(2):
            pairing = invoke("Kino-Associer.cmd", "--quiet")
            self.assertEqual(pairing.returncode, 0)
            self.assertNotIn(b"PRIVATE KEY", pairing.stdout)
            line = pairing.stdout.decode("ascii").splitlines()[-1]
            self.assertTrue(setup_guest.key_blob(line))
            self.assertEqual(line, (local / "T5ZR-Kino/ssh-upload/id_ed25519.pub").read_text().strip())
            if _ == 0:
                first = line
            else:
                self.assertEqual(first, line)
        pin = local / "T5ZR-Kino/ssh-upload/debian.pin"
        pin.write_text("changed")
        self.assertEqual(invoke("Kino-Sync.cmd").returncode, 1)
        self.assertEqual(pin.read_text(), "changed")
