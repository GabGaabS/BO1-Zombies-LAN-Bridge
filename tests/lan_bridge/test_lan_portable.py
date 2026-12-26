"""Verify the guest ZIP without starting T5 or using a real game profile."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools.lan_bridge.lan_menu import build, portable, run


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / "guest.zip"
        self.zone = build.build()
        self.bindings = b'bind F9 "openmenu t5zr_lan"\r\n'
        self.configs = {"zrfront.cfg": b"ui_netSource\r\n", "zrback.cfg": b"// % & $ '" * 1400}

    def test_exact_pack_and_no_replacement(self):
        portable.build_pack(self.dest, self.zone, self.bindings, self.configs)
        with ZipFile(self.dest) as archive:
            self.assertCountEqual(archive.namelist(), ["Kino-Portable.cmd", "Kino-Journal.cmd",
                                                       "description.txt", "mod.ff"])
            self.assertEqual(archive.read("mod.ff"), self.zone)
            self.assertEqual(archive.read("description.txt"), (portable.HERE / "description.txt").read_bytes())
            command = archive.read("Kino-Portable.cmd")
            self.assertNotIn(b"--local-only", command)
            self.assertIn(b" -lan ", command)
            self.assertIn(b"+set fs_game mods/t5zr_party ", command)
            self.assertIn(b"+set cl_allowDownload 0 ", command)
            self.assertNotIn(b"+connect", command)
            self.assertNotIn(b"python", command.lower())
            self.assertNotIn(b"__COUNT__", command)
            self.assertNotIn(b"__REPORT__", command)
            self.assertLess(len(command.split(b"exit /b 0")[0]), 8191)
            self.assertLess(len(command.split(b":report\r\n")[1].split(b"::CFG")[0]), 8191)
            reader = archive.read("Kino-Journal.cmd")
            for token in (b"Start-Process", b"bootstrapper", b"::CFG", b"Kino-Portable.cmd", b"__REPORT__"):
                self.assertNotIn(token, reader)
        with self.assertRaises(FileExistsError):
            portable.build_pack(self.dest, self.zone, self.bindings, {})

    def test_counter_only_adds_the_offline_reader(self):
        counter = "Kino-Compteur.cmd"
        expected = (portable.HERE / counter).read_text("ascii").replace("\n", "\r\n").encode("ascii")
        for i, flags in enumerate(([], ["--from-lobby"])):
            with self.subTest(flags=flags):
                plain = self.root / f"plain-{i}.zip"
                counted = self.root / f"counted-{i}.zip"
                self.assertEqual(run.main(["--pack-portable", str(plain), *flags]), 0)
                self.assertEqual(run.main(["--pack-portable", str(counted), "--with-counter", *flags]), 0)
                with ZipFile(plain) as original, ZipFile(counted) as archive:
                    self.assertNotIn(counter, original.namelist())
                    self.assertCountEqual(archive.namelist(), [*original.namelist(), counter])
                    self.assertEqual(archive.read(counter), expected)
                    for name in original.namelist():
                        self.assertEqual(archive.read(name), original.read(name))
                    self.assertNotIn(b"Kino-Sync", archive.read("Kino-Portable.cmd"))

    def test_counter_requires_pack_portable(self):
        with patch("sys.stderr") as errors, self.assertRaises(SystemExit) as exc:
            run.main(["--with-counter"])
        self.assertEqual(exc.exception.code, 2)
        self.assertIn("--with-counter exige --pack-portable", errors.write.call_args.args[0])

    def test_local_only_keeps_the_standard_profile_and_exits_before_sync(self):
        sync = b"@exit /b 99\r\n"
        portable.build_pack(self.dest, self.zone, self.bindings, self.configs, sync=sync)
        with ZipFile(self.dest) as archive:
            self.assertEqual(archive.read("Kino-Sync.cmd"), sync)
            command = archive.read("Kino-Portable.cmd")
            self.assertNotIn(b"--local-only", archive.read("Kino-Journal.cmd"))
        start = b"Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList $argsT5 -WindowStyle Normal"
        before, after = command.split(b"if($env:KINO_LOCAL_ONLY -eq '1')")
        local, synced = after.split(b"$sync=Join-Path", 1)
        self.assertIn(b'if /i "%~1"=="--local-only"', before)
        self.assertIn(b"[IO.File]::WriteAllBytes", before)
        self.assertIn(b"if($check)", before)
        self.assertIn(b"+set logfile 2 +exec zrinit.cfg", before)
        self.assertIn(start + b";", local)
        self.assertLess(local.index(start), local.index(b"exit 0"))
        for token in (b"Kino-Sync", b"console.log", b"ssh", b"--session"):
            self.assertNotIn(token, before + local)
        self.assertIn(start + b" -PassThru", synced)
        self.assertIn(b"& $sync --session", synced)

    @unittest.skipUnless(os.name == "nt", "CMD and Windows PowerShell required")
    def test_local_only_without_sync_file_or_real_game(self):
        bindings, configs = run.profile_files(party=True)
        portable.build_pack(self.dest, build.build(party=True), bindings, configs, sync=b"@exit /b 99\r\n")
        with ZipFile(self.dest) as archive:
            for name in ("Kino-Portable.cmd", "mod.ff", "description.txt"):
                archive.extract(name, self.root)
        # Substitute both process commands and the game lookup in the temporary copy.
        path = self.root / "Kino-Portable.cmd"
        cmd = path.read_text("ascii").replace("Start-Process", "Start-Fixture").replace("Get-Process", "Get-Fixture")
        game = next(line for line in cmd.splitlines() if line.startswith('  "$game=Join-Path'))
        cmd = cmd.replace(game, '  "$game=$root;" ^')
        cmd = cmd.replace("$check=$env:", "function Get-Fixture {} function Start-Fixture {Write-Host 'SIMULATED'}; $check=$env:")
        path.write_text(cmd, "ascii", newline="\r\n")
        local = self.root / "fake"
        root = local / "Plutonium"
        (root / "bin").mkdir(parents=True)
        (root / "bin/plutonium-bootstrapper-win32.exe").touch()
        (root / "BlackOps.exe").touch()

        def invoke(*args):
            return subprocess.run([os.environ["COMSPEC"], "/d", "/c", path.name, *args], cwd=self.root,
                                  env={**os.environ, "LOCALAPPDATA": str(local), "KINO_LOCAL_ONLY": "1"},
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=20)

        for args in (("--local-only", "--check"), ("--report", "--local-only"), ("--typo",)):
            result = invoke(*args)
            self.assertEqual(result.returncode, 2, (args, result.stdout, result.stderr))
        result = invoke("--local-only")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count(b"SIMULATED"), 1)
        self.assertNotIn(b"journal BO1 complet", result.stdout)
        profile, = (local / "T5ZR-Kino").glob("party_*")
        for folder in (profile / "main", profile / run.PARTY):
            for name, value in {"zrinit.cfg": bindings, **configs}.items():
                self.assertEqual((folder / name).read_bytes(), value)
        self.assertEqual(invoke("--check").returncode, 0)
        default = invoke()
        self.assertEqual(default.returncode, 1)
        self.assertNotIn(b"SIMULATED", default.stdout)

    def test_unsafe_config_names_fail_before_writing(self):
        for key in ["zrinit.cfg", "ZRInit.cfg", "../zrtest.cfg", "zr&other.cfg", "zr\\foo.cfg", "nul.cfg"]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                portable.build_pack(self.dest, self.zone, self.bindings, {key: b"x"})
        self.assertFalse(self.dest.exists())

    @unittest.skipUnless(os.name == "nt", "CMD and Windows PowerShell required")
    def test_report_selects_only_latest_profile_without_installation(self):
        portable.build_pack(self.dest, self.zone, self.bindings, self.configs)
        with ZipFile(self.dest) as archive:
            archive.extract("Kino-Portable.cmd", self.root)
        local = self.root / "PRIVATE"
        base = local / "T5ZR-Kino"

        def report(expected, status=0):
            result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "Kino-Portable.cmd", "--report"],
                                    cwd=self.root, env={**os.environ, "LOCALAPPDATA": str(local)},
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
            self.assertEqual(result.returncode, status, result.stdout + result.stderr)
            self.assertEqual(result.stderr, b"")
            self.assertEqual(result.stdout.decode("ascii").splitlines(), expected)
            self.assertFalse((local / "Plutonium").exists())

        def log(name):
            path = base / name / "mods/t5zr_party/console.log"
            path.parent.mkdir(parents=True)
            return path

        report(["report_unavailable"], 1)
        log("party_" + "a" * 32).write_bytes(b"Successfully joined party\n")
        latest = log("party_" + "b" * 32)
        log("party_wrong").write_bytes(b"Successfully joined lobby\n")
        report(["report_unavailable"], 1)
        latest.write_bytes(b"PRIVATE\nSetting potentialHost.addr to %s\nSuccessfully joined lobby")
        report(["no_markers"])
        latest.write_bytes(b"^7execing zrlist.cfg from disk\r\nexecing zrscan.cfg from disk\r\n"
                           b"execing zrrow.cfg from disk\nexecing zrrow.cfg from disk\n"
                           b"execing zrselect.cfg from disk\nexecing zrjoin.cfg from disk\n"
                           b"CL_ConnectParty() was called, calling Party_StopParty\n"
                           b"Setting potentialHost.addr to 192.0.2.1:1234\n"
                           b"Calling PartyClient_JoinParty() PRIVATE\nReceived joinParty PRIVATE\n"
                           b"EXE_ERR_CANNOTJOININPROGRESS\nSuccessfully joined party!\n")
        report(["ui_list_opened", "ui_refresh_requested", "ui_selection_changed", "ui_selection_changed",
                "ui_confirmation_requested", "ui_confirm_pressed", "connect_party_called",
                "potential_host_set", "join_attempt", "join_received", "already_running", "joined_lobby"])
        latest.write_bytes(b"^7Asking if another party has room for 1 players\r\n"
                           b"Asking if another party has room for 5 players\n"
                           b"connect timeout after 5010ms (realtime is 8712345)\r\n"
                           b"dwCheckConnections() Secure socket timed out. countedAddrHandle PRIVATE\n"
                           b"Received joinParty PRIVATE\nRequest for 1 players to join the PRIVATE\n"
                           b"Received memberJoin but we are not the host.  Telling them it failed\n"
                           b"Got stray memberJoin message\nGot duplicate memberJoin message from client PRIVATE\n")
        report(["room_query_prepared", "party_reply_timeout", "secure_socket_timeout", "join_received",
                "host_join_request", "member_join_received", "member_join_received", "member_join_received"])
        latest.write_bytes(b"Calling PartyHost_StartParty PRIVATE\nCalling dwCreateSession PRIVATE\n"
                           b"Registered new address handle (not resolved) in slot PRIVATE\n"
                           b"dwCheckConnections() Secure socket timing out in 5 seconds. PRIVATE\n"
                           b"DTLS established PRIVATE\n")
        report(["host_start", "session_create_requested", "address_pending", "secure_socket_wait",
                "session_established"])
        self.assertEqual(len(list(base.iterdir())), 3)

    @unittest.skipUnless(os.name == "nt", "CMD and Windows PowerShell required")
    def test_full_report_and_export_are_scoped_to_the_requested_guest(self):
        portable.build_pack(self.dest, self.zone, self.bindings, self.configs)
        with ZipFile(self.dest) as archive:
            archive.extract("Kino-Portable.cmd", self.root)
        local = self.root / "PRIVATE"
        base = local / "T5ZR-Kino"

        def invoke(*args, status=0):
            result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "Kino-Portable.cmd", *args],
                                    cwd=self.root, env={**os.environ, "LOCALAPPDATA": str(local)},
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
            self.assertEqual(result.returncode, status, result.stdout + result.stderr)
            self.assertEqual(result.stderr, b"")
            self.assertFalse((local / "Plutonium").exists())
            return result.stdout.decode("ascii").splitlines()

        def fixture(folder, mod, data):
            path = base / folder / "mods" / mod / "console.log"
            path.parent.mkdir(parents=True)
            path.write_bytes(data)
            return path

        padding = b"PRIVATE 192.0.2.1:1234\r\n" * 6500
        current = b"execing zrlist.cfg from disk\r\n" + padding + b"execing zrrow.cfg from disk\n"
        legacy = b"Received connectRes!\r\n" + padding + b"Received mod dl info response!\r\n"
        party = fixture("party_" + "1" * 32, "t5zr_party", current)
        self.assertEqual(invoke("--report", "--legacy", status=1), ["report_unavailable"])
        fixture("portable_" + "2" * 32, "t5zr_link", b"Successfully joined lobby\n")
        previous = fixture("portable_" + "3" * 32, "t5zr_link", b"")
        self.assertEqual(invoke("--report", "--legacy"), ["no_markers"])
        previous.write_bytes(legacy)
        fixture("portable_wrong", "t5zr_link", b"Successfully joined lobby\n")
        for kind, args, source, original, labels in (
            ("party", (), party, current, ["ui_list_opened", "ui_selection_changed"]),
            ("portable", ("--legacy",), previous, legacy, ["direct_reply", "mod_info_received"]),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(invoke("--report", *args), labels)
                names = invoke("--export", *args)
                self.assertEqual(len(names), 1)
                self.assertRegex(names[0], rf"^kino-{kind}-[0-9a-f]{{32}}\.log$")
                self.assertEqual((base / names[0]).read_bytes(), original)
                self.assertEqual(source.read_bytes(), original)
        self.assertEqual(len(list(base.glob("*.log"))), 2)
        self.assertEqual(sum(p.is_dir() for p in base.iterdir()), 4)

    @unittest.skipUnless(os.name == "nt", "CMD and Windows PowerShell required")
    def test_journal_alone_reads_legacy_without_launching(self):
        portable.build_pack(self.dest, self.zone, self.bindings, self.configs)
        with ZipFile(self.dest) as archive:
            archive.extract("Kino-Journal.cmd", self.root)
        local = self.root / "private"
        base = local / "T5ZR-Kino"
        source = base / ("portable_" + "a" * 32) / "mods/t5zr_link/console.log"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"Received connectRes! PRIVATE\nReceived mod dl info response!\r\n")
        result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "Kino-Journal.cmd"],
                                cwd=self.root, env={**os.environ, "LOCALAPPDATA": str(local)},
                                input=b"\r\n", capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, b"")
        self.assertNotIn(b"PRIVATE", result.stdout)
        self.assertIn(b"direct_reply", result.stdout)
        self.assertIn(b"mod_info_received", result.stdout)
        self.assertIn(b"report_unavailable", result.stdout)
        self.assertFalse((local / "Plutonium").exists())
        copies = list(base.glob("kino-portable-*.log"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), source.read_bytes())

    @unittest.skipUnless(os.name == "nt", "CMD and Windows PowerShell required")
    def test_check_only_in_a_fake_installation(self):
        self.zone = build.build(party=True)
        self.bindings, self.configs = run.profile_files(party=True)
        portable.build_pack(self.dest, self.zone, self.bindings, self.configs)
        unpacked = self.root / "Kino & guest"
        with ZipFile(self.dest) as archive:
            archive.extractall(unpacked)
        local = self.root / "fake"
        plutonium = local / "Plutonium"
        (plutonium / "bin").mkdir(parents=True)
        (plutonium / "bin/plutonium-bootstrapper-win32.exe").touch()

        def verify(success):
            result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "Kino-Portable.cmd", "--check"],
                                    cwd=unpacked, env={**os.environ, "LOCALAPPDATA": str(local)},
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
            self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

        installed = plutonium / "storage/t5/mods/t5zr_party/mod.ff"
        (unpacked / "mod.ff").write_bytes(b"incorrect")
        verify(False)
        self.assertFalse(installed.exists())
        (unpacked / "mod.ff").write_bytes(self.zone)
        verify(True)
        verify(True)
        self.assertEqual(installed.read_bytes(), self.zone)
        installed.write_bytes(b"custom")
        verify(False)
        self.assertEqual(installed.read_bytes(), b"custom")
        profiles = list((local / "T5ZR-Kino").glob("party_*"))
        self.assertEqual(len(profiles), 2)
        for profile in profiles:
            for folder in (profile / "main", profile / "mods/t5zr_party"):
                for name, value in {"zrinit.cfg": self.bindings, **self.configs}.items():
                    self.assertEqual((folder / name).read_bytes(), value)
