import base64
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.lan_bridge import compat, framed


PS5 = "192.168.5.11"
DEVICE = PS5 + "/26"
BROADCAST = "192.168.5.63"
PORT = 17476
FRAME = b"\x00\x04" + b"\xff" * 4 + b"2getinfo xxx" + b"\x81\xdb"
ORIGIN = 1_700_000_000_000_000_000
SECOND = 1_000_000_000


def packet(payload=FRAME, *, sport=PORT, dport=PORT, dst=BROADCAST):
    return {"event": "datagram", "direction": "observed", "source": [PS5, sport],
            "destination": [dst, dport], "payload_b64": base64.b64encode(payload).decode("ascii")}


class FramedPhaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2])
        self.addCleanup(folder.cleanup)
        self.paths = [Path(folder.name) / f"private-{i}.jsonl" for i in range(5)]
        self.device = compat.lan_interface(DEVICE)
        guard = patch("socket.socket", side_effect=AssertionError("unexpected network operation"))
        guard.start()
        self.addCleanup(guard.stop)
        for i in range(5):
            self.write(i)

    def write(self, i, packets=None, *, begin=None, duration=30, session=None, summary=None):
        if begin is None:
            begin = ORIGIN + i * 150 * SECOND
        if packets is None:
            packets = [packet(), packet(dst="255.255.255.255")] if i in (2, 4) else []
        first = {"event": "session", "mode": "capture", "hosts": [PS5], "broadcast_prefix": 26,
                 "timestamp_ns": begin, "interface": "private-interface"}
        last = {"event": "summary", "stop_reason": "duration", "packets": len(packets),
                "timestamp_ns": begin + round(duration * SECOND), "frames_examined": 200}
        first.update(session or {})
        last.update(summary or {})
        rows = [first]
        for offset, row in enumerate(packets, 1):
            rows.append({"timestamp_ns": begin + offset * SECOND, **row})
        rows.append(last)
        self.paths[i].write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def check(self, eligible):
        report, reference = framed.read_phases(self.device, self.paths)
        self.assertIs(report["eligible"], eligible)
        self.assertIsInstance(report["phases"], dict)
        self.assertEqual(len(report["phases"]), 5)
        self.assertIsInstance(report["issues"], list)
        self.assertTrue(all(isinstance(issue, str) for issue in report["issues"]))
        self.assertEqual(bool(report["issues"]), not eligible)
        self.assertEqual(reference, FRAME if eligible else None)

    def test_repeated_exact_frame_in_both_searches_ignores_other_ports(self):
        background = packet(b"unrelated", sport=57621, dport=57621)
        self.write(0, [background])
        self.write(2, [packet(), background, packet(), packet()], duration=30.6)
        self.write(3, [packet(sport=5000, dport=5000)])
        self.check(True)

    def test_each_control_excludes_the_port_even_for_unknown_payloads(self):
        for i in (0, 1, 3):
            for payload in (FRAME, b"other"):
                with self.subTest(phase=i, payload=payload):
                    self.write(i, [packet(payload)])
                    self.check(False)
                    self.write(i)

    def test_each_search_needs_repetition_and_no_unexpected_traffic(self):
        for i in (2, 4):
            for rows in ([], [packet()], [packet(), packet(), packet(b"other")],
                         [packet(sport=4000)] * 2, [packet(FRAME[:-1])] * 2,
                         [packet(FRAME + b"!")] * 2, [packet(FRAME.replace(b"xxx", b"xyz"))] * 2):
                with self.subTest(phase=i, rows=rows):
                    self.write(i, rows)
                    self.check(False)
            self.write(i)

    def test_opaque_suffix_must_match_within_and_between_searches(self):
        different = packet(FRAME[:-1] + b"X")
        for rows in ([different, different], [packet(), packet(), different]):
            with self.subTest(rows=rows):
                self.write(4, rows)
                self.check(False)

    def test_check_command_returns_only_a_public_report_even_if_ineligible(self):
        for eligible in (True, False):
            with self.subTest(eligible=eligible):
                self.write(1, [] if eligible else [packet()])
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = framed.main(["check", "--ps5", DEVICE, "--captures", *map(str, self.paths)])
                self.assertEqual(code, 0)
                self.assertIs(json.loads(out.getvalue())["eligible"], eligible)
                for secret in (PS5, BROADCAST, "private-", "xxx", FRAME.hex(),
                               base64.b64encode(FRAME).decode("ascii"), hashlib.sha256(FRAME).hexdigest()):
                    self.assertNotIn(secret, out.getvalue() + err.getvalue())

    def test_missing_or_inconsistent_control_metadata_is_not_a_negative_control(self):
        for fields in ({"mode": "relay"}, {"hosts": ["192.168.5.12"]}, {"broadcast_prefix": 24},
                       {"interface": "another-interface"}, {"interface": None},
                       {"timestamp_ns": None}, {"timestamp_ns": False}):
            with self.subTest(session=fields), self.assertRaises(ValueError):
                self.write(0, session=fields)
                framed.read_phases(self.device, self.paths)
        for fields in ({"packets": 1}, {"stop_reason": "interrupted"}, {"timestamp_ns": None}):
            with self.subTest(summary=fields), self.assertRaises(ValueError):
                self.write(0, summary=fields)
                framed.read_phases(self.device, self.paths)
        self.write(0)
        rows = self.paths[0].read_text(encoding="utf-8").splitlines()
        self.paths[0].write_text(rows[0] + "\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            framed.read_phases(self.device, self.paths)

    def test_reused_reversed_or_overlapping_intervals_are_invalid(self):
        for indices in ([0, 1, 2, 3, 2], [0, 1, 4, 3, 2], [0, 1, 2, 3]):
            with self.subTest(indices=indices), self.assertRaises(ValueError):
                framed.read_phases(self.device, [self.paths[i] for i in indices])
        self.write(1, begin=ORIGIN + 29 * SECOND)
        with self.assertRaises(ValueError):
            framed.read_phases(self.device, self.paths)

    def test_durations_must_be_bounded_and_comparable(self):
        self.write(3, duration=31.5)
        with self.assertRaises(ValueError):
            framed.read_phases(self.device, self.paths)
        for duration in (9, 122):
            for i in range(5):
                self.write(i, duration=duration)
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                framed.read_phases(self.device, self.paths)

    def test_packet_times_must_be_ordered_and_inside_the_capture(self):
        for offsets in ((-1, 1), (2, 1), (1, 31)):
            packets = [dict(packet(), timestamp_ns=ORIGIN + (300 + n) * SECOND) for n in offsets]
            self.write(2, packets)
            with self.subTest(offsets=offsets), self.assertRaises(ValueError):
                framed.read_phases(self.device, self.paths)


if __name__ == "__main__":
    unittest.main()
