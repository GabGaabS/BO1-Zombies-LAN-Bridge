import base64
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.lan_bridge import compare_broadcasts as compare


PS5 = "192.168.9.4"
PC = "192.168.9.7"
BROADCAST = "192.168.9.63"
ORIGIN = 1_700_000_000_000_000_000
PRIVATE = b"\x00\xff\xa5private-example"
FRAMED = bytes((0, 4)) + b"\xff" * 4 + b"2getinfo xxx" + b"ZZ"


def packet(host, second, data=PRIVATE, source=3074, port=5000, destination=BROADCAST):
    return {"event": "datagram", "direction": "observed",
            "timestamp_ns": ORIGIN + round(second * 1e9),
            "source": [host, source], "destination": [destination, port],
            "payload_b64": base64.b64encode(data).decode("ascii")}


class CompareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2])
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.ps5 = self.capture(PS5, [packet(PS5, 1)])
        self.pc = self.capture(PC, [packet(PC, 1)])

    def capture(self, host, packets, session=None, summary=None):
        first = {"event": "session", "mode": "capture", "hosts": [host], "broadcast_prefix": 26,
                 "timestamp_ns": ORIGIN, "interface": "private-example"}
        last = {"event": "summary", "stop_reason": "duration", "packets": len(packets),
                "timestamp_ns": ORIGIN + 10_000_000_000}
        first.update(session or {})
        last.update(summary or {})
        path = self.folder / ("private-console.jsonl" if host == PS5 else "private-computer.jsonl")
        path.write_text("".join(json.dumps(row) + "\n" for row in [first, *packets, last]), encoding="utf-8")
        return str(path)

    def run_cli(self, *options, fail=False):
        args = ["--ps5", PS5 + "/26", self.ps5, "--pc", PC + "/26", self.pc, "--pc-ports", *options]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                patch("socket.socket", side_effect=AssertionError("unexpected network operation")):
            if fail:
                with self.assertRaises(SystemExit) as exc:
                    compare.main(args)
                self.assertEqual(exc.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
            else:
                self.assertEqual(compare.main(args), 0)
        for secret in (PS5, PC, "private-", PRIVATE.hex(), base64.b64encode(PRIVATE).decode("ascii"),
                       hashlib.sha256(PRIVATE).hexdigest(), "xxx", "privatecommand",
                       FRAMED.hex(), base64.b64encode(FRAMED).decode("ascii"), hashlib.sha256(FRAMED).hexdigest()):
            self.assertNotIn(secret, out.getvalue() + err.getvalue())
        if not fail:
            return json.loads(out.getvalue())

    def test_compare_binary_broadcasts_with_explicit_source_port_filter(self):
        self.capture(PS5, [
            packet(PS5, 1), packet(PS5, 2),
            packet(PS5, 3, b"\xff\xff\xff\xffgetinfo private-example", port=5500),
        ])
        self.capture(PC, [
            packet(PC, 1, source=1234, port=3074),
            packet(PC, 2, source=28960, destination="255.255.255.255"),
            packet(PC, 3, b"\xff\xff\xff\xffgetinfo private-example", source=1234, port=5500),
            packet(PC, 4, b"other binary", source=3074),
            packet(PC, 5, destination=PS5), packet(PS5, 6), packet(PC, 7, destination="192.168.9.255"),
        ])
        report = self.run_cli("3074", "28960")
        self.assertEqual(report["ps5"]["packets"], 3)
        self.assertEqual(report["pc_all"]["packets"], 4)
        self.assertEqual(report["pc_selected"]["packets"], 2)
        self.assertEqual(report["pc_selected"]["packets_per_second"], 0.2)
        self.assertEqual(report["pc_selected"]["source_ports"], {"28960": 1, "3074": 1})
        self.assertEqual(report["pc_selected"]["destination_ports"], {"5000": 2})
        self.assertEqual(report["ps5_vs_pc_all"]["common_exact_payloads"], 2)
        self.assertEqual(report["ps5_vs_pc_all"]["paired_exact_packets"], 3)
        self.assertEqual(report["ps5_vs_pc_selected"]["common_exact_payloads"], 1)
        self.assertEqual(report["ps5_vs_pc_selected"]["common_payload_sizes"], {str(len(PRIVATE)): 1})
        self.assertFalse(report["application_identified"])
        self.assertTrue(report["broadcasts_only"])

    def test_query_counters_are_allowlisted_and_respect_the_window_and_source_filter(self):
        self.capture(PS5, [packet(PS5, 1, FRAMED), packet(PS5, 2, FRAMED),
                           packet(PS5, 3, FRAMED, destination=PC)])
        self.capture(PC, [
            packet(PC, 1, FRAMED), packet(PC, 2, FRAMED, source=1234),
            packet(PC, 3, b"\xff" * 4 + b"GETINFO private-example"),
            packet(PC, 4, b"\xff" * 4 + b"privatecommand"),
            packet(PC, 5, b"\xff" * 4 + b"getstatus"),
        ])
        result = self.run_cli("3074", "--start", "2", "--end", "5")
        self.assertEqual(result["ps5"]["framed_queries"], {"getinfo": 2})
        self.assertEqual(result["ps5"]["direct_queries"], {})
        self.assertEqual(result["pc_all"]["framed_queries"], {"getinfo": 1})
        self.assertEqual(result["pc_all"]["direct_queries"], {"getinfo": 1})
        self.assertEqual(result["pc_selected"]["framed_queries"], {})
        self.assertEqual(result["pc_selected"]["direct_queries"], {"getinfo": 1})
        self.assertEqual(result["ps5_vs_pc_selected"]["common_exact_payloads"], 0)
        self.assertNotRegex(json.dumps(result), r':\s*"')

    def test_console_window_bounds_are_independent_and_end_is_exclusive(self):
        self.capture(PS5, [packet(PS5, t, FRAMED) for t in (1, 2, 2.5, 3)])
        self.capture(PC, [packet(PC, t, FRAMED) for t in (1, 5, 6)])
        report = self.run_cli("3074", "--ps5-start", "2", "--ps5-end", "3",
                              "--start", "5", "--end", "6")
        self.assertEqual(report["ps5"]["framed_queries"], {"getinfo": 2})
        self.assertEqual(report["ps5_window"]["duration_seconds"], 1)
        self.assertEqual(report["pc_selected"]["framed_queries"], {"getinfo": 1})
        self.assertEqual(report["ps5_vs_pc_selected"]["paired_exact_packets"], 1)
        self.run_cli("3074", "--ps5-start", "2", "--ps5-end", "1", fail=True)
        self.run_cli("3074", "--ps5-end", "11", fail=True)

    def test_window_is_relative_to_pc_session_only_and_excludes_end(self):
        self.capture(PC, [packet(PC, s) for s in (4, 4.25, 4.5, 5, 6)])
        report = self.run_cli("3074", "--start", "4.25", "--end", "5")
        self.assertEqual(report["ps5"]["packets"], 1)
        self.assertEqual(report["pc_selected"]["packets"], 2)
        self.assertEqual(report["pc_all"]["packets"], 2)
        self.assertEqual(report["pc_window"]["duration_seconds"], 0.75)
        self.assertAlmostEqual(report["pc_all"]["packets_per_second"], 2 / 0.75, places=5)
        self.assertEqual(self.run_cli("3074", "--end", "4")["pc_all"]["packets"], 0)
        self.assertEqual(self.run_cli("3074", "--start", "5")["pc_all"]["packets"], 2)

    def test_only_bounded_numeric_aggregates_are_printed(self):
        for host in (PC, PS5):
            self.capture(host, [packet(host, 1, bytes(i), source=3000 + i, port=5000 + i) for i in range(100)])
        result = self.run_cli(*map(str, range(3000, 3100)))
        self.assertEqual(result["pc_all"]["source_port_count"], 100)
        self.assertEqual(result["ps5_vs_pc_selected"]["common_exact_payloads"], 100)
        for profile in ("ps5", "pc_all", "pc_selected"):
            for key in ("source_ports", "destination_ports", "payload_sizes", "frequent_broadcasts"):
                self.assertEqual(len(result[profile][key]), compare.TOP)
        self.assertEqual(len(result["pc_source_port_filter"]), compare.TOP)
        self.assertEqual(len(result["ps5_vs_pc_selected"]["common_payload_sizes"]), compare.TOP)
        self.assertNotRegex(json.dumps(result), r':\s*"')

    def test_empty_and_interrupted_captures_are_distinguished(self):
        self.capture(PC, [], summary={"stop_reason": "interrupted"})
        result = self.run_cli("3074")
        self.assertFalse(result["pc_window"]["capture_completed"])
        self.assertTrue(result["ps5_window"]["capture_completed"])
        self.assertEqual(result["pc_all"]["packets"], 0)
        self.assertFalse(result["compatibility_established"])

    def test_invalid_bounds_and_device_addresses(self):
        for port in ("0", "-1", "65536"):
            self.run_cli(port, fail=True)
        for left, right in (("-1", "5"), ("0", "nan"), ("1", "inf"), ("3", "3"), ("6", "5"), ("0", "11")):
            self.run_cli("3074", "--start", left, "--end", right, fail=True)
        for address in ("192.168.9.0/26", BROADCAST + "/26", "10.1.1.1/4", PC, "8.8.8.8/24"):
            with self.assertRaises(ValueError):
                compare.device_address(address)

    def test_mismatched_metadata_or_inconsistent_timestamps_are_rejected(self):
        for fields in ({"mode": "relay"}, {"hosts": [PS5]}, {"broadcast_prefix": 24},
                       {"timestamp_ns": None}, {"timestamp_ns": False}, {"timestamp_ns": 2**64}):
            with self.subTest(session=fields):
                self.capture(PC, [packet(PC, 1)], session=fields)
                self.run_cli("3074", fail=True)
        for fields in ({"stop_reason": "network_error"}, {"packets": 2}, {"timestamp_ns": None},
                       {"timestamp_ns": ORIGIN - 1}, {"timestamp_ns": ORIGIN + 1}):
            with self.subTest(summary=fields):
                self.capture(PC, [packet(PC, 1)], summary=fields)
                self.run_cli("3074", fail=True)
        for offsets in ((5, 4), (-1,), (11,)):
            self.capture(PC, [packet(PC, s) for s in offsets])
            self.run_cli("3074", fail=True)


if __name__ == "__main__":
    unittest.main()
