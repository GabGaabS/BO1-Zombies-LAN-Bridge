"""Synthetic log windows and local standard input only."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.lan_bridge import invitation_witness as witness


INVITE = b"^2Invite success^7\r\n"
REQUEST = b"Request for 1 players to join the PRIVATE lobby\n"
ACCEPT = b"Accepting incoming party member PRIVATE\n"
SEQUENCE = INVITE + REQUEST + ACCEPT
COUNTS = (9, 9, 0, 7, 0)


class InvitationWitnessTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.log = self.root / "Plutonium/storage/t5/main/console.log"
        self.log.parent.mkdir(parents=True)
        self.log.write_bytes(b"PRIVATE\n" + SEQUENCE)

    def append(self, data):
        with self.log.open("ab") as stream:
            stream.write(data)

    def observe(self, data, counts=COUNTS):
        start = witness.begin(self.log)
        self.append(data)
        result = witness.finish(start, counts)
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("console.log", json.dumps(result))
        return result

    def test_single_success_compared_with_ps5_snapshot(self):
        result = self.observe(SEQUENCE)
        self.assertEqual(result["coverage"], "complete_lines")
        self.assertEqual(result["invitation"], "accepted")
        self.assertEqual(result["comparison"], "game_read_observed")
        self.assertEqual(result["pc"]["reads"], 7)
        self.assertEqual(result["ps5"], {"udp": 6, "indicated": 6, "reads": 0,
                                         "unattributed": 0, "dropped": 0})

    def test_isolated_and_connected_references_are_not_live_pc_counts(self):
        result = self.observe(SEQUENCE, (16, 16, 0, 16, 0))
        history = result["ps5_history"]
        self.assertEqual(result["ps5_profile"], "isolated_lan")
        self.assertEqual(history["isolated_lan"]["windows"], result["ps5"])
        self.assertEqual(history["connected"]["windows"], {"udp": 7, "reads": 7, "dropped": 0})
        self.assertEqual(history["connected"]["host_replies"], 7)
        self.assertEqual(result["pc"]["reads"], 16)
        self.assertNotIn("bad_security_id", json.dumps(result))
        missing = self.observe(SEQUENCE, None)
        self.assertIsNone(missing["pc"])
        self.assertEqual(missing["comparison"], "missing_counters")
        self.assertEqual(missing["ps5_history"], history)

    def test_reads_cannot_replace_admission_and_old_lines_do_not_count(self):
        for data, state in ((b"", "unobserved"), (b"PRIVATE: Invite success\n", "unobserved"),
                            (INVITE, "sent"), (INVITE + REQUEST, "requested"),
                            (REQUEST + ACCEPT, "ambiguous"), (INVITE + ACCEPT, "ambiguous"),
                            (INVITE + INVITE + REQUEST + ACCEPT, "ambiguous"),
                            (INVITE + REQUEST + b"Rejecting incoming party member PRIVATE\n", "rejected"),
                            (SEQUENCE.replace(b"1 players", b"2 players"), "ambiguous"),
                            (INVITE + b"Party_StopParty\n" + REQUEST + ACCEPT, "invalidated"),
                            (SEQUENCE + b"Calling dwCreateSession\n", "invalidated"),
                            (SEQUENCE + b"----- FS_Startup -----\n", "invalidated")):
            with self.subTest(state=state, data=data):
                result = self.observe(data)
                self.assertEqual(result["invitation"], state)
                self.assertEqual(result["comparison"], "admission_unconfirmed")

    def test_success_without_app_reads_remains_distinct_from_no_traffic(self):
        for counts, outcome in ((None, "missing_counters"),
                                ((0, 0, 0, 0, 0), "no_matching_traffic"),
                                ((2, 2, 0, 0, 0), "admission_without_observed_read"),
                                ((2, 2, 0, 0, 1), "other_context_only"),
                                ((4, 3, 0, 2, 0), "inconclusive_counters"),
                                ((4, 4, 1, 3, 0), "inconclusive_counters"),
                                ((4, 4, 0, 3, 2), "inconclusive_counters")):
            with self.subTest(counts=counts):
                result = self.observe(SEQUENCE, counts)
                self.assertEqual(result["invitation"], "accepted")
                self.assertEqual(result["comparison"], outcome)

    def test_invalid_counts_never_pass_through_to_report(self):
        for counts in (("PRIVATE", 2, 0, 0, 0), (False, 1, 0, 0, 0), (0, 0, -1, 0, 0),
                       (0xffffffff + 1, 0, 0, 0, 0), (1, 2), "PRIVATE"):
            with self.assertRaisesRegex(ValueError, "^invalid_counters$"):
                self.observe(SEQUENCE, counts)

    def test_partial_rotated_and_expired_windows(self):
        self.assertEqual(self.observe(SEQUENCE + b"Invite")["coverage"], "partial_end")
        with self.assertRaisesRegex(ValueError, "partial_start"):
            witness.begin(self.log)
        self.append(b" success\n")
        start = witness.begin(self.log)
        self.log.rename(self.log.with_name("old.log"))
        self.log.write_bytes(SEQUENCE * 10)
        self.assertEqual(witness.finish(start)["coverage"], "log_changed")
        with patch.object(witness.time, "monotonic", side_effect=[20, 141]):
            self.assertEqual(self.observe(SEQUENCE)["coverage"], "expired")
        self.assertEqual(self.observe(b"\n" * (witness.events.LIMIT + 1))["coverage"], "over_limit")

    def test_fixed_end_excludes_writes_during_parsing(self):
        start = witness.begin(self.log)
        self.append(INVITE)
        read = witness.events._read_window

        def append_after_stop(path, begin, end):
            self.append(REQUEST + ACCEPT)
            return read(path, begin, end)

        with patch.object(witness.events, "_read_window", append_after_stop):
            self.assertEqual(witness.finish(start)["invitation"], "sent")

    def test_controller_handshake(self):
        for stop, outcome in (("STOP 9 9 0 7 0", "game_read_observed"),
                              ("STOP", "missing_counters"), ("STOP PRIVATE", None)):
            with subprocess.Popen([sys.executable, "-B", "-u", witness.__file__],
                                  env=dict(os.environ, LOCALAPPDATA=str(self.root)),
                                  text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as proc:
                try:
                    self.assertEqual(proc.stdout.readline(), "READY\n")
                    self.append(SEQUENCE)
                    proc.stdin.write("START\n")
                    proc.stdin.flush()
                    self.assertEqual(proc.stdout.readline(), "ACTIVE\n")
                    self.append(SEQUENCE)
                    output, err = proc.communicate(stop + "\n", timeout=5)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                self.assertEqual(err, "")
                self.assertNotIn("PRIVATE", output)
                if outcome is None:
                    self.assertEqual((output, proc.returncode), ("", 2))
                else:
                    self.assertEqual(proc.returncode, 0)
                    self.assertEqual(json.loads(output)["comparison"], outcome)


if __name__ == "__main__":
    unittest.main()
