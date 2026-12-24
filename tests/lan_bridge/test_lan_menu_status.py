"""Synthetic, local-only checks for the menu status reader."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.lan_bridge.lan_menu import status


FIELDS = (
    ("systemlink", "1"), ("onlinegame", "0"), ("shortversion", "r1234"),
    ("zombiemode", "1"), ("party_host", "1"), ("systemlinkparty", "1"),
    ("systemlinkpartyandhost", "1"), ("xblive_privatematch", "0"),
    ("ui_mapname", "zombie_theater"), ("ui_gametype", "zom"),
    ("party_maxplayers", "4"), ("ui_netSource", "0"), ("fs_game", "mods/t5zr_link"),
)


def snapshot(fields=FIELDS, **changes):
    rows = ["execing zrfront.cfg from disk"]
    for key, value in fields:
        rows.append(f'"{key}" is: "{changes.get(key, value)}^7" default: "PRIVATE^7"')
        rows.append("  Domain is any text")
    return ("\r\n".join(rows) + "\r\n").encode()


class MenuStatusTests(unittest.TestCase):
    def test_party_guest_does_not_claim_a_host_or_network_delivery(self):
        mode = {"fs_game": "mods/t5zr_party"}
        guest = dict(mode, party_host=0, systemlinkparty=0, systemlinkpartyandhost=0)
        stamp = b'"ui_lastServerRefresh_0" is: "PRIVATE 12, 2026   1:05^7" default: ""\n'
        self.assertEqual(status.status(snapshot(**mode) + stamp), status.HOST)
        self.assertEqual(status.status(snapshot(**guest)), status.LIST_READY)
        self.assertEqual(status.status(snapshot(**guest) + stamp), status.SCAN_TIME)
        for flags in (mode, guest):
            self.assertEqual(status.status(snapshot(**flags, ui_netSource=1) + stamp), status.OTHER)
            self.assertEqual(status.status(snapshot(**flags, onlinegame=1)), status.OTHER)

    def test_search_readback_is_local_and_never_claims_network_delivery(self):
        fields = dict(party_host=0, systemlinkparty=0, systemlinkpartyandhost=0, fs_game="mods/t5zr_scan")
        stamp = b'"ui_lastServerRefresh_0" is: "PRIVATE 12, 2026   1:05^7" default: ""\n'
        self.assertEqual(status.status(snapshot(**fields)), status.SCAN_READY)
        self.assertEqual(status.status(snapshot(**fields) + stamp), status.SCAN_TIME)
        self.assertEqual(status.status(snapshot(**fields, ui_netSource=1) + stamp), status.OTHER)
        self.assertEqual(status.status(snapshot() + stamp), status.HOST)
        self.assertEqual(status.status(stamp), status.UNKNOWN)

    def test_only_complete_host_matches(self):
        self.assertEqual(status.status(snapshot()), status.HOST)
        for key, value in FIELDS:
            if key in ("shortversion", "xblive_privatematch", "ui_netSource"):
                continue
            with self.subTest(key=key):
                bad = "0" if value == "1" else "1" if value == "0" else "PRIVATE"
                self.assertNotEqual(status.status(snapshot(**{key: bad})), status.HOST)

    def test_profile_selection_is_not_hosting(self):
        selected = snapshot(party_host=0, systemlinkparty=0, systemlinkpartyandhost=0)
        self.assertEqual(status.status(snapshot() + selected), status.READY)
        self.assertEqual(status.status(selected + snapshot()), status.HOST)
        self.assertEqual(status.status(snapshot() + snapshot(onlinegame=1)), status.OTHER)

    def test_incomplete_or_reordered_snapshot_cannot_fall_back_to_an_old_one(self):
        for tail in (snapshot(FIELDS[:-1]), snapshot(FIELDS[1:]), snapshot(FIELDS[::-1]),
                     snapshot(FIELDS[:2] + FIELDS), snapshot().replace(b"ui_gametype", b"unrelated"),
                     snapshot().rsplit(b"\r\n", 2)[0], b"execing zrfront.cfg from disk\r\n",
                     b"execing zrfront.cfg from fastfile\n", b"]exec zrfront.cfg\r\n",
                     b"execing zrfront.cfg fro"):
            self.assertEqual(status.status(snapshot() + tail), status.UNKNOWN)

    def test_chatter_does_not_change_the_latest_readback(self):
        self.assertEqual(status.status(snapshot() + b"PRIVATE\nincomplete chatter"), status.HOST)
        self.assertEqual(status.status(snapshot(ui_mapname="zombie^1_theater")), status.OTHER)
        self.assertEqual(status.status(snapshot().replace(b"execing ", b"PRIVATE execing ")), status.UNKNOWN)

    def test_party_and_process_boundaries_clear_the_last_snapshot(self):
        for event in (b"CL_Live_StopParty()", b"CL_Live_StartPartyHost()", b"Calling Party_StopParty()",
                      b"Calling PartyHost_StartParty()", b"Calling dwCreateSession", b"Party_StopParty",
                      b"----- FS_Startup -----", b"logfile opened", b"----- CL_Shutdown -----",
                      b"----- Server Shutdown -----", b"]xstopparty", b"]disconnect"):
            marker = b"^2" + event + b"^7\n"
            self.assertEqual(status.status(snapshot() + marker), status.UNKNOWN)
            self.assertEqual(status.status(marker + snapshot()), status.HOST)

    def test_tail_limit_and_partial_first_line(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "console.log"
            path.write_bytes(snapshot() + b"\n" * status.LIMIT)
            self.assertEqual(status.read_status(path), status.UNKNOWN)
            path.write_bytes(b"PRIVATE" + snapshot().ljust(status.LIMIT, b"\n"))
            self.assertEqual(status.read_status(path), status.UNKNOWN)
            path.write_bytes(b"\n" * status.LIMIT + snapshot())
            self.assertEqual(status.read_status(path), status.HOST)

    def test_standalone_cli_never_echoes_a_path_or_user_value(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "PRIVATE.log"
            command = [sys.executable, "-I", "-B", status.__file__, str(path)]
            for available in (False, True):
                if available:
                    path.write_bytes(b"PRIVATE\n" + snapshot(ui_mapname="PRIVATE"))
                process = subprocess.run(command, cwd=root, capture_output=True, timeout=10)
                self.assertEqual(process.returncode, 0 if available else 1)
                self.assertTrue(process.stdout or process.stderr)
                self.assertNotIn(b"PRIVATE", process.stdout + process.stderr)
                if available:
                    self.assertEqual(process.stdout.decode("utf-8").strip(), status.OTHER)


if __name__ == "__main__":
    unittest.main()
