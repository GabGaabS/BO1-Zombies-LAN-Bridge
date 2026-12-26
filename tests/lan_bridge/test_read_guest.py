"""Fixture-only tests for the desktop reader. No SSH process is started."""

import contextlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.lan_bridge.lan_menu import read_guest as reader


class ReadGuestTests(unittest.TestCase):
    def invoke(self, *args, data=b"", rows=None, failure=None):
        if rows is None:
            rows = [[0, "party", len(data)]] if data else []
        stdout, stderr = StringIO(), StringIO()
        response = SimpleNamespace(stdout=json.dumps(rows).encode() + b"\n" + data)
        with patch.object(subprocess, "run", return_value=response, side_effect=failure) as call:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                result = reader.main(args)
        cmd = call.call_args.args[0]
        self.assertIn("StrictHostKeyChecking=yes", cmd)
        self.assertIn("BatchMode=yes", cmd)
        self.assertEqual(cmd[-2:], ["t5zr-debian", "python3 -I -B -"])
        self.assertIs(call.call_args.kwargs["stderr"], subprocess.DEVNULL)
        return result, stdout.getvalue() + stderr.getvalue(), call.call_args.kwargs["input"]

    def test_complete_live_file_and_redaction(self):
        data = (b"^7execing zrlist.cfg from disk\r\n" + b"PRIVATE\n" * 17000 +
                b"Setting potentialHost.addr to 192.0.2.1:1234\n" +
                b"Received joinParty PRIVATE\n" * 2 + b"Successfully joined lobby")
        code, output, script = self.invoke(data=data)
        self.assertEqual(code, 0)
        self.assertIn(b"index=1\nlegacy=False\n", script)
        self.assertIn("1970-01-01 00:00:00 UTC", output)
        self.assertIn("1   ui_list_opened", output)
        self.assertIn("17002   potential_host_set", output)
        self.assertIn("17003   join_received", output)
        self.assertIn("17004   join_received", output)
        self.assertNotIn("joined_lobby", output)
        self.assertNotIn("PRIVATE", output)
        self.assertNotIn("192.0.2.", output)

    def test_browser_counts_are_per_line_never_a_join_or_a_selection(self):
        data = (b"]\\openmenu t5zr_refreshPRIVATE\r\n"
                b"]\\openmenu t5zr_refresh\r\nexecing zrscan.cfg from disk\r\n"
                b"^21 servers listed in browser with 0 players.^7\r\n"
                b"0 servers listed in browser with 0 players.\n"
                b"1 servers not listed (filtered out by game browser settings)\n"
                b"PRIVATE 2 servers listed in browser with 1 players.\n"
                b"1000000 servers listed in browser with 1 players.\n"
                b"1 servers listed in browser with 1 players.")
        self.assertEqual(list(reader.events(data)), [
            (1, "ui_refresh_extra_input"), (3, "ui_refresh_requested"),
            (4, "browser_listed"), (5, "browser_listed"), (6, "browser_filtered")])
        code, out, _ = self.invoke(data=data)
        self.assertEqual(code, 0)
        self.assertIn("serveurs=1 joueurs=0", out)
        self.assertIn("serveurs=0 joueurs=0", out)
        self.assertIn("filtrés=1", out)
        self.assertNotIn("joueurs=1", out)
        self.assertNotIn("PRIVATE", out)

    def test_browser_ping_is_redacted_and_separate_from_admission(self):
        data = (b"^5ping time 12ms from 192.0.2.1:28965^7\r\n"
                b"ping time 12ms from 192.0.2.1:28965 PRIVATE\n")
        self.assertEqual(list(reader.events(data)), [(1, "browser_ping")])
        code, out, _ = self.invoke(data=data)
        self.assertEqual(code, 0)
        self.assertIn("browser_ping", out)
        self.assertNotIn("192.0.", out)
        self.assertNotIn("28965", out)

    def test_confirm_can_be_logged_after_native_call_without_lobby_admission(self):
        data = (b"execing zrselect.cfg from disk\n"
                b"CL_ConnectParty() was called, calling Party_StopParty\n"
                b"execing zrjoin.cfg from disk\n"
                b"dwCheckConnections() Secure socket timed out. countedAddrHandle PRIVATE\n"
                b"Unable to connect to 0.255.0.255:0, aborting\n"
                b"ERROR: EXE_HOSTUNREACH\n")
        self.assertEqual(list(reader.events(data)), [
            (1, "ui_confirmation_requested"), (2, "connect_party_called"),
            (3, "ui_confirm_pressed"), (4, "secure_socket_timeout"),
            (5, "empty_endpoint_reported"), (6, "host_unreachable")])
        _, out, _ = self.invoke(data=data)
        self.assertNotIn("0.255.", out)
        self.assertNotIn("PRIVATE", out)

    def test_latest_search_cannot_reuse_previous_join_or_count(self):
        refresh = b"execing zrscan.cfg from disk\n"
        result = b"1 servers listed in browser with 1 players.\n"
        old = refresh + result + b"execing zrjoin.cfg from disk\nERROR: EXE_HOSTUNREACH\n"
        data = old + b"execing zrlist.cfg from disk\n" + refresh + result
        code, out, _ = self.invoke("--latest-search", data=data)
        self.assertEqual(code, 0)
        self.assertIn("6   ui_refresh_requested", out)
        self.assertIn("7   browser_listed   serveurs=1 joueurs=1", out)
        self.assertNotIn("ui_confirm_pressed", out)
        self.assertNotIn("host_unreachable", out)
        for suffix in (refresh, b"execing zrlist.cfg from disk\n", b"execing zrs"):
            _, out, _ = self.invoke("--latest-search", data=data + suffix)
            self.assertNotIn("browser_listed", out)

    def test_latest_dialog_keeps_either_confirm_order_without_old_join(self):
        refresh = b"execing zrscan.cfg from disk\n1 servers listed in browser with 1 players.\n"
        dialog = b"execing zrselect.cfg from disk\n"
        confirm = b"execing zrjoin.cfg from disk\n"
        call = b"CL_ConnectParty() was called, calling Party_StopParty\n"
        old = refresh + dialog + confirm + call + b"Calling PartyClient_JoinParty()\nSuccessfully joined lobby\n"
        counts = [(1, "ui_refresh_requested"), (2, "browser_listed   serveurs=1 joueurs=1")]
        self.assertEqual(reader.latest_search(old + dialog), counts + [(8, "ui_confirmation_requested")])
        for pair, first, second in ((call + confirm, "connect_party_called", "ui_confirm_pressed"),
                                    (confirm + call, "ui_confirm_pressed", "connect_party_called")):
            data = old + dialog + pair + b"ERROR: EXE_HOSTUNREACH\n"
            self.assertEqual(reader.latest_search(data), counts + [
                (8, "ui_confirmation_requested"), (9, first), (10, second), (11, "host_unreachable")])
            _, out, _ = self.invoke("--latest-search", data=data)
            self.assertNotIn("joined_lobby", out)
            self.assertNotIn("join_attempt", out)
            self.assertIn("Un appel local ne confirme", out)
            self.assertEqual(list(reader.events(data)).count((7, "joined_lobby")), 1)

    def test_repeated_native_call_without_new_dialog_starts_fresh(self):
        call = b"CL_ConnectParty() was called, calling Party_StopParty\n"
        data = (b"execing zrlist.cfg from disk\n" + call + b"execing zrjoin.cfg from disk\n"
                b"ERROR: EXE_HOSTUNREACH\n" + call + b"Setting potentialHost.addr to PRIVATE\n")
        self.assertEqual(reader.latest_search(data), [
            (1, "ui_list_opened"), (5, "connect_party_called"), (6, "potential_host_set")])
        _, out, _ = self.invoke("--latest-search", data=data)
        self.assertNotIn("PRIVATE", out)
        self.assertNotIn("host_unreachable", out)

    def test_log_or_filesystem_restart_needs_a_new_search(self):
        old = b"execing zrscan.cfg from disk\n1 servers listed in browser with 1 players.\n"
        for restart, label in ((b"^7logfile opened on PRIVATE\r\n", "logfile_opened"),
                               (b"----- FS_Startup -----\n", "fs_startup")):
            data = old + restart + b"Successfully joined lobby\n"
            self.assertEqual(reader.latest_search(data), [])
            self.assertIn((3, label), list(reader.events(data)))
            self.assertEqual(reader.latest_search(data + b"execing zrlist.cfg from disk\n"),
                             [(5, "ui_list_opened")])
            _, out, _ = self.invoke(data=data)
            self.assertNotIn("PRIVATE", out)
        self.assertEqual(reader.latest_search(old + b"]echo logfile opened on PRIVATE\n"),
                         reader.latest_search(old))

    def test_error_address_is_classified_without_a_wire_port_or_a_rejection(self):
        data = (b"Unable to connect to 127.0.0.1:524, aborting\n"
                b"Error: Sys_SendPacket: WSAENETUNREACH\n"
                b"Unable to connect to 192.0.2.3:3074, aborting\n"
                b"PRIVATE Sys_SendPacket: WSAENETUNREACH\n")
        self.assertEqual(list(reader.events(data)), [
            (1, "loopback_endpoint_reported"), (2, "send_network_unreachable")])
        _, out, _ = self.invoke(data=data)
        for token in ("PRIVATE", "524", "3074", "127.0.", "192.0.", "join_refused"):
            self.assertNotIn(token, out)

    def test_listing_legacy_and_index(self):
        rows = [[123, "party", 2], [12, "portable", 3]]
        code, out, script = self.invoke("--list", rows=rows)
        self.assertEqual(code, 0)
        self.assertIn(b"index=0\n", script)
        self.assertIn("portable   3 octets", out)
        self.assertEqual(self.invoke("--index", "2", rows=rows, data=b"ab\n")[0], 0)
        self.assertEqual(self.invoke("--index", "3", rows=rows)[0], 1)
        self.assertIn(b"legacy=True\n", self.invoke("--legacy")[2])
        self.assertIn("Aucun journal", self.invoke()[1])

    def test_rejects_malformed_metadata_and_private_errors(self):
        for rows in ([[0, "PRIVATE", 3]], [[0, "party", reader.LIMIT + 1]],
                     [[0, "party", 4]], "PRIVATE"):
            code, out, _ = self.invoke(rows=rows, data=b"ab\n")
            self.assertNotEqual(code, 0)
            self.assertNotIn("PRIVATE", out)
        code, out, _ = self.invoke(failure=subprocess.TimeoutExpired("PRIVATE", 45))
        self.assertNotEqual(code, 0)
        self.assertNotIn("PRIVATE", out)
        with patch.object(subprocess, "run") as call, self.assertRaises(ValueError):
            reader.fetch("1; echo PRIVATE", False)
        call.assert_not_called()

    def test_remote_program_reads_only_the_requested_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            inbox = home / "kino-journal-v1" / "inbox"
            inbox.mkdir(parents=True)
            for kind, stamp, body in (("portable", 101, b"old"), ("party", 102, b"new"),
                                      ("other", 103, b"PRIVATE")):
                file = inbox / (kind + "-" + "a" * 32 + ".log")
                file.write_bytes(body)
                file.chmod(0o600)
                os.utime(file, (stamp, stamp))
            (inbox / "party-bad.log").write_bytes(b"PRIVATE")
            # Emulate Linux permission bits and open flags in a Windows fixture.
            lstat = Path.lstat

            def attrs(path):
                original = lstat(path)
                return SimpleNamespace(st_mode=original.st_mode & ~0o077, st_size=original.st_size,
                                       st_mtime_ns=original.st_mtime_ns, st_nlink=original.st_nlink,
                                       st_ino=original.st_ino, st_dev=original.st_dev)

            def read(index, legacy=False):
                out = BytesIO()
                with patch.object(Path, "home", return_value=home), patch.object(Path, "lstat", attrs), \
                        patch.object(os, "O_NOFOLLOW", 0, create=True), \
                        patch.object(os, "O_NONBLOCK", 0, create=True), \
                        contextlib.redirect_stdout(SimpleNamespace(buffer=out)):
                    exec(reader.REMOTE, dict(index=index, legacy=legacy, limit=reader.LIMIT,
                                             max_files=reader.MAX_FILES))
                head, body = out.getvalue().split(b"\n", 1)
                return json.loads(head), body

            self.assertEqual(read(0), ([[102, "party", 3], [101, "portable", 3]], b""))
            self.assertEqual(read(1)[1], b"new")
            self.assertEqual(read(2)[1], b"old")
            self.assertEqual(read(1, True), ([[101, "portable", 3]], b"old"))


if __name__ == "__main__":
    unittest.main()
