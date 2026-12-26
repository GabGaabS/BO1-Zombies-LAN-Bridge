import argparse
import base64
import io
import json
from pathlib import Path
import socket
import struct
import tempfile
import unittest
from unittest.mock import patch

from tools.lan_bridge import analyze, capture

TEST_ROOT = Path(__file__).resolve().parents[2]


def ethernet_udp(payload=b"hello", source="192.168.1.20", destination="192.168.1.50", tags=(), fragment=0, ihl=5):
    udp = struct.pack("!HHHH", 3074, 3074, 8 + len(payload), 0) + payload
    ip = struct.pack("!BBHHHBBH4s4s", 0x40 | ihl, 0, ihl * 4 + len(udp), 0, fragment, 64, 17, 0,
                     socket.inet_aton(source), socket.inet_aton(destination)) + bytes((ihl - 5) * 4) + udp
    ethernet = bytes(12)
    for tag in tags:
        ethernet += struct.pack("!HH", tag, 1)
    return ethernet + struct.pack("!H", 0x0800) + ip


def record(payload=b"hello", timestamp=100, direction="observed"):
    return {"event": "datagram", "direction": direction, "timestamp_ns": timestamp,
            "source": ["192.168.1.20", 3074], "destination": ["192.168.1.50", 3074],
            "payload_b64": base64.b64encode(payload).decode("ascii")}


class FrameTests(unittest.TestCase):
    def test_ipv4_udp_with_options_and_ethernet_padding(self):
        parsed = capture.parse_ethernet_udp(ethernet_udp(b"discovery", ihl=6) + bytes(20))
        self.assertEqual(parsed, {"source": ["192.168.1.20", 3074], "destination": ["192.168.1.50", 3074], "payload": b"discovery"})

    def test_single_and_double_vlan(self):
        for tags in ((0x8100,), (0x88A8, 0x8100)):
            with self.subTest(tags=tags):
                self.assertEqual(capture.parse_ethernet_udp(ethernet_udp(tags=tags))["payload"], b"hello")
        self.assertIsNone(capture.parse_ethernet_udp(ethernet_udp(tags=(0x8100,) * 3)))

    def test_fragments_truncation_and_non_udp_are_ignored(self):
        for fragment in (1, 0x2000):
            self.assertIsNone(capture.parse_ethernet_udp(ethernet_udp(fragment=fragment)))
        frame = ethernet_udp()
        for length in (0, 13, 20, 33, len(frame) - 1):
            with self.subTest(length=length):
                self.assertIsNone(capture.parse_ethernet_udp(frame[:length]))
        tcp = bytearray(frame)
        tcp[14 + 9] = 6
        self.assertIsNone(capture.parse_ethernet_udp(tcp))
        ipv6 = bytearray(frame)
        ipv6[12:14] = b"\x86\xdd"
        self.assertIsNone(capture.parse_ethernet_udp(ipv6))

    def test_bad_headers_and_udp_lengths_are_ignored(self):
        for version_ihl in (0x44, 0x65):
            frame = bytearray(ethernet_udp())
            frame[14] = version_ihl
            self.assertIsNone(capture.parse_ethernet_udp(frame))
        for udp_length in (0, 7, 60000):
            frame = bytearray(ethernet_udp())
            struct.pack_into("!H", frame, 14 + 20 + 4, udp_length)
            self.assertIsNone(capture.parse_ethernet_udp(frame))


class CaptureTests(unittest.TestCase):
    def test_slow_socket_setup_does_not_consume_capture_time(self):
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp, \
                patch.object(capture.socket, "AF_PACKET", 17, create=True), \
                patch.object(capture.socket, "socket") as factory, patch.object(capture, "time") as clock:
            output = Path(temp) / "trace.jsonl"
            args = capture.build_parser().parse_args([
                "--host", "192.168.1.20", "--interface", "test0", "--output", str(output),
                "--duration", "1", "--max-packets", "1",
            ])
            receiver = factory.return_value.__enter__.return_value
            clock.monotonic.return_value = 0.0
            clock.time_ns.side_effect = lambda: int(clock.monotonic.return_value * 1e9)

            def bind(address):
                clock.monotonic.return_value = 2.0

            def receive(size):
                clock.monotonic.return_value = 2.25
                return ethernet_udp()

            receiver.bind.side_effect = bind
            receiver.recv.side_effect = receive
            summary = capture.capture(args)
            self.assertEqual(summary["stop_reason"], "max_packets")
            self.assertEqual(summary["elapsed_seconds"], 0.25)
            trace = analyze.load_trace(output)
            self.assertEqual(trace.session_ns, 2_000_000_000)
            self.assertEqual(trace.first_ns, 2_250_000_000)

    def test_wait_is_capped_and_frames_returned_at_or_after_deadline_are_excluded(self):
        for last in (1.0, 1.2):
            with self.subTest(last=last), tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp, \
                    patch.object(capture.socket, "AF_PACKET", 17, create=True), \
                    patch.object(capture.socket, "socket") as factory, patch.object(capture, "time") as clock:
                output = Path(temp) / "trace.jsonl"
                args = capture.build_parser().parse_args([
                    "--host", "192.168.1.20", "--interface", "test0", "--output", str(output), "--duration", "1",
                ])
                receiver = factory.return_value.__enter__.return_value
                clock.monotonic.return_value = 0.0
                clock.time_ns.side_effect = lambda: int(clock.monotonic.return_value * 1e9)
                times = iter((0.5, 0.75, last))

                def receive(size):
                    clock.monotonic.return_value = next(times)
                    if clock.monotonic.return_value == 0.5:
                        raise socket.timeout
                    return ethernet_udp()

                receiver.recv.side_effect = receive
                summary = capture.capture(args)
                self.assertEqual(summary["stop_reason"], "duration")
                self.assertEqual(summary["frames_examined"], 1)
                self.assertEqual(summary["packets"], 1)
                self.assertEqual(analyze.load_trace(output).last_ns, 750_000_000)
                self.assertEqual(receiver.settimeout.call_args.args, (0.25,))

    def test_filters_hosts_and_stops_at_packet_limit(self):
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            output = Path(temp) / "trace.jsonl"
            args = argparse.Namespace(host=["192.168.1.20"], interface="test0", output=output,
                                      duration=120, max_packets=1, max_frames=200000, max_bytes=4096)
            frames = [ethernet_udp(source="192.168.1.99"), ethernet_udp(b"hello")]
            with patch.object(capture.socket, "AF_PACKET", 17, create=True), patch.object(capture.socket, "socket") as factory:
                receiver = factory.return_value.__enter__.return_value
                receiver.recv.side_effect = frames
                summary = capture.capture(args)
            self.assertEqual(summary["packets"], 1)
            self.assertEqual(summary["frames_examined"], 2)
            self.assertEqual(summary["stop_reason"], "max_packets")
            lines = [json.loads(line) for line in output.read_text().splitlines()]
            self.assertEqual([line["event"] for line in lines], ["session", "datagram", "summary"])
            self.assertNotIn("broadcast_prefix", lines[0])
            self.assertLessEqual(output.stat().st_size, args.max_bytes)
            trace = analyze.load_trace(output)
            self.assertEqual(trace.packets, 1)
            self.assertEqual(trace.session_mode, "capture")
            self.assertEqual(trace.as_dict()["summary"], {
                "stop_reason": "max_packets", "packets": 1, "frames_examined": 2,
            })

    def test_broadcast_filter_records_only_outbound_local_and_limited_broadcasts(self):
        frames = [
            ethernet_udp(b"unicast"),
            ethernet_udp(b"inbound", source="192.168.1.50", destination="192.168.1.20"),
            ethernet_udp(b"foreign", source="192.168.1.50", destination="192.168.1.63"),
            ethernet_udp(b"other network", destination="192.168.1.255"),
            ethernet_udp(b"multicast", destination="224.0.0.1"),
            ethernet_udp(b"directed", destination="192.168.1.63", tags=(0x8100,)),
            ethernet_udp(b"limited", destination="255.255.255.255"),
        ]
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            output = Path(temp) / "trace.jsonl"
            args = capture.build_parser().parse_args([
                "--host", "192.168.1.20", "--broadcast-prefix", "26", "--interface", "test0",
                "--output", str(output), "--max-frames", str(len(frames)),
            ])
            with patch.object(capture.socket, "AF_PACKET", 17, create=True), patch.object(capture.socket, "socket") as factory:
                factory.return_value.__enter__.return_value.recv.side_effect = frames
                summary = capture.capture(args)
            self.assertEqual(summary["frames_examined"], len(frames))
            self.assertEqual(summary["packets"], 2)
            self.assertEqual(summary["stop_reason"], "max_frames")
            lines = [json.loads(line) for line in output.read_text().splitlines()]
            self.assertEqual(lines[0]["hosts"], ["192.168.1.20"])
            self.assertEqual(lines[0]["broadcast_prefix"], 26)
            self.assertEqual([base64.b64decode(row["payload_b64"]) for row in lines[1:-1]], [b"directed", b"limited"])
            self.assertEqual(analyze.load_trace(output).packets, 2)

    def test_broadcast_subnet_validation_precedes_socket_creation(self):
        for host, prefix, destination in (
            ("192.168.1.20", 24, "192.168.1.255"), ("10.0.0.1", 8, "10.255.255.255"),
            ("172.17.1.1", 12, "172.31.255.255"), ("127.0.0.2", 30, "127.0.0.3"),
        ):
            with self.subTest(host=host, prefix=prefix):
                self.assertEqual(capture.broadcast_destinations([host], prefix), {destination, "255.255.255.255"})
        invalid = (
            (["192.168.1.20", "192.168.1.20"], 24), (["192.168.1.20", "192.168.1.21"], 24),
            (["192.168.1.64"], 26), (["192.168.1.127"], 26), (["192.168.1.20"], 15),
            (["172.17.1.1"], 11), (["169.254.1.1"], 24), (["192.0.2.1"], 24),
            (["10.1.1.1"], 31), (["10.1.1.1"], 32), (["10.1.1.1"], 24.0),
        )
        with patch.object(capture.socket, "socket") as factory:
            for hosts, prefix in invalid:
                with self.subTest(hosts=hosts, prefix=prefix), self.assertRaises(ValueError):
                    capture.capture(argparse.Namespace(host=hosts, broadcast_prefix=prefix))
            factory.assert_not_called()

    def test_byte_limit_writes_summary_and_never_overwrites(self):
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            output = Path(temp) / "trace.jsonl"
            args = argparse.Namespace(host=["192.168.1.20"], interface="test0", output=output,
                                      duration=120, max_packets=10, max_frames=200000, max_bytes=4096)
            with patch.object(capture.socket, "AF_PACKET", 17, create=True), patch.object(capture.socket, "socket") as factory:
                receiver = factory.return_value.__enter__.return_value
                receiver.recv.return_value = ethernet_udp(bytes(3000))
                summary = capture.capture(args)
                previous = output.read_bytes()
                with self.assertRaises(FileExistsError):
                    capture.capture(args)
            self.assertEqual(summary["packets"], 0)
            self.assertEqual(summary["stop_reason"], "max_bytes")
            self.assertEqual(output.read_bytes(), previous)
            self.assertLessEqual(len(previous), args.max_bytes)
            self.assertTrue(analyze.load_trace(output).summary_seen)

    def test_irrelevant_frames_are_bounded_and_interrupt_preserves_summary(self):
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            for frames, expected in (([ethernet_udp(source="192.168.1.99")], "max_frames"), ([KeyboardInterrupt], "interrupted")):
                with self.subTest(reason=expected):
                    output = Path(temp) / f"{expected}.jsonl"
                    args = argparse.Namespace(host=["192.168.1.20"], interface="test0", output=output,
                                              duration=120, max_packets=10, max_frames=1, max_bytes=4096)
                    with patch.object(capture.socket, "AF_PACKET", 17, create=True), patch.object(capture.socket, "socket") as factory:
                        receiver = factory.return_value.__enter__.return_value
                        receiver.recv.side_effect = frames
                        summary = capture.capture(args)
                    self.assertEqual(summary["stop_reason"], expected)
                    self.assertEqual(summary["packets"], 0)
                    self.assertTrue(analyze.load_trace(output).summary_seen)

    def test_cli_limits_and_host_validation(self):
        parser = capture.build_parser()
        valid = parser.parse_args(["--interface", "eth0", "--host", "192.168.1.20", "--output", "new.jsonl"])
        self.assertEqual(valid.duration, 120)
        self.assertEqual(capture.lan_ipv4("127.0.0.1"), "127.0.0.1")
        for host in ("0.0.0.0", "example.com", "8.8.8.8", "239.1.2.3"):
            with self.subTest(host=host), self.assertRaises(argparse.ArgumentTypeError):
                capture.lan_ipv4(host)
        for duration in ("0", "3601", "nan"):
            with self.subTest(duration=duration), self.assertRaises(argparse.ArgumentTypeError):
                capture.bounded_int(1, 3600)(duration)


class AnalysisTests(unittest.TestCase):
    def write_trace(self, directory, name, records):
        path = Path(directory) / name
        path.write_text("".join(json.dumps(item) + "\n" for item in records), encoding="utf-8")
        return path

    def test_oob_binary_and_text_are_observations_only(self):
        text = analyze.inspect_payload(b"\xff\xff\xff\xffgetinfo nonce")
        self.assertEqual(text["command"], "getinfo")
        binary = analyze.inspect_payload(b"\xff\xff\xff\xff\x03ABCDEFGH\\protocol\\2121\\mapname\\zombie_theater\x00")
        self.assertEqual(binary["kind"], "oob_binary_candidate")
        self.assertNotIn("command", binary)
        self.assertEqual(binary["protocol_fields"], ["2121"])
        self.assertEqual(len(binary["prefix_hex"]), 32)
        self.assertNotIn("protocol_fields", analyze.inspect_payload(b"arbitrary\\protocol\\2121\\"))
        self.assertEqual(analyze.inspect_payload(b"")["kind"], "empty")

    def test_framed_getinfo_requires_exact_prefix_and_two_opaque_bytes(self):
        prefix = bytes((0, 4)) + b"\xff" * 4 + b"2getinfo xxx"
        for tail in (b"ZZ", b"\x00\n", b"\xff\x01"):
            result = analyze.inspect_payload(prefix + tail)
            self.assertEqual(result["kind"], "framed_getinfo_candidate")
            self.assertEqual(result["framed_command"], "getinfo")
            self.assertNotIn("command", result)
            self.assertNotIn("protocol_fields", result)
        for index in range(len(prefix)):
            changed = bytearray(prefix)
            changed[index] ^= 1
            with self.subTest(changed=index):
                self.assertNotIn("framed_command", analyze.inspect_payload(bytes(changed) + b"ZZ"))
        for data in (prefix, prefix + b"Z", prefix + b"ZZZ", b"x" + prefix + b"Z",
                     b"\xff" * 4 + b"2getinfo xxxZZ", b"\xff" * 4 + b"getinfo xxx"):
            self.assertNotIn("framed_command", analyze.inspect_payload(data))

    def test_trace_summary_and_comparison(self):
        common = b"\xff\xff\xff\xffgetstatus abc"
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            first_path = self.write_trace(temp, "first.jsonl", [{"event": "session"}, record(common), record(b"one", 1000000100), {"event": "summary"}])
            second_path = self.write_trace(temp, "second.jsonl", [record(common), record(b"two")])
            first, second = analyze.load_trace(first_path), analyze.load_trace(second_path)
            summary = first.as_dict()
            self.assertIsNone(summary["session_mode"])
            self.assertIsNone(second.session_mode)
            self.assertEqual(summary["packets"], 2)
            self.assertEqual(summary["duration_seconds"], 1)
            self.assertTrue(summary["summary_record_present"])
            self.assertEqual(summary["summary"], {})
            self.assertFalse(second.as_dict()["summary_record_present"])
            self.assertIsNone(second.as_dict()["summary"])
            compared = analyze.compare_traces(first, second)
            self.assertEqual(compared["common_exact_payloads"], 1)
            self.assertEqual(compared["common_exact_payloads_by_direction"]["observed"], 1)
            self.assertEqual(compared["only_first_exact_payloads"], 1)
            self.assertEqual(compared["common_oob_commands"], ["getstatus"])
            self.assertIn("do not establish game compatibility", compared["limitation"])

    def test_exact_matches_require_the_same_direction_and_count_unique_payloads(self):
        outbound = record(b"same", direction="client_to_target")
        inbound = record(b"same", direction="target_to_client")
        reply = record(b"reply", direction="target_to_client")
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            first = analyze.load_trace(self.write_trace(temp, "first.jsonl", [outbound, reply, reply]))
            second = analyze.load_trace(self.write_trace(temp, "second.jsonl", [inbound, reply, record(b"same")]))
            compared = analyze.compare_traces(first, second)
            self.assertEqual(compared["common_exact_payloads"], 2)
            self.assertEqual(compared["common_exact_payloads_by_direction"], {
                "observed": 0, "client_to_target": 0, "target_to_client": 1,
            })

    def test_cli_reports_relay_counters_and_missing_summary(self):
        counters = {
            "client_to_target": 1, "target_to_client": 0, "bytes_forwarded": 5,
            "dropped_wrong_client": 2, "dropped_new_endpoint": 3, "dropped_oversize": 4,
            "dropped_rate": 5, "dropped_no_client": 0, "network_errors": 1, "client_ports_pinned": 1,
            "dropped_before_discovery": 6,
        }
        summary = {"event": "summary", "reason": "network_error", "private": "omit me", **counters}
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            first = self.write_trace(temp, "relay.jsonl", [record(direction="client_to_target"), summary])
            second = self.write_trace(temp, "unfinished.jsonl", [record(direction="client_to_target")])
            args = [str(first), "--compare", str(second)]
            with patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(analyze.main(args + ["--json"]), 0)
                report = json.loads(output.getvalue())
            self.assertEqual(report["traces"][0]["summary"], {"stop_reason": "network_error", **counters})
            self.assertIsNone(report["traces"][1]["summary"])
            self.assertEqual(report["comparison"]["common_exact_payloads_by_direction"]["client_to_target"], 1)
            with patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(analyze.main(args), 0)
                text = output.getvalue()
            self.assertIn("stop_reason=network_error", text)
            self.assertIn("dropped_new_endpoint=3", text)
            self.assertIn("dropped_before_discovery=6", text)
            self.assertIn("No summary record", text)
            self.assertIn("Exact matches by direction", text)
            self.assertNotIn("omit me", text)

    def test_callback_reuses_inspection_for_valid_datagrams_only(self):
        events = []
        valid = record(b"synthetic")
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            path = self.write_trace(temp, "bad.jsonl", [
                {"event": "session"}, valid, {"event": "network_error"}, record(direction="unknown"),
            ])
            with patch.object(analyze, "inspect_payload", wraps=analyze.inspect_payload) as inspect:
                with self.assertRaisesRegex(ValueError, r"bad\.jsonl:4:"):
                    analyze.load_trace(path, on_datagram=lambda row, info: events.append((row, info)))
                inspect.assert_called_once_with(b"synthetic")
            self.assertEqual(events, [(valid, analyze.inspect_payload(b"synthetic"))])

    def test_sessions_and_summaries_cannot_be_merged(self):
        session = {"event": "session", "mode": "capture"}
        summary = {"event": "summary"}
        cases = ([session, session], [record(), session], [summary, summary], [summary, record()],
                 [summary, session], [summary, {"event": "network_error"}])
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            for rows in cases:
                with self.subTest(rows=rows):
                    path = self.write_trace(temp, "merged.jsonl", rows)
                    with self.assertRaisesRegex(ValueError, r"merged\.jsonl:2:"):
                        analyze.load_trace(path)

    def test_relay_session_allows_multiple_client_ports_in_both_directions(self):
        request = record(direction="client_to_target")
        response = dict(record(direction="target_to_client"), source=request["destination"],
                        destination=[request["source"][0], 3800])
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            for fields in ({}, {"client": request["source"][0]}, {"target": request["destination"]},
                           {"client": request["source"][0], "target": request["destination"]}):
                with self.subTest(fields=fields):
                    session = {"event": "session", "mode": "relay", **fields}
                    path = self.write_trace(temp, "relay.jsonl", [session, request, response])
                    result = analyze.load_trace(path)
                    self.assertEqual(result.as_dict()["session_mode"], "relay")
                    self.assertEqual(result.packets, 2)

    def test_invalid_session_metadata_and_datagrams_are_rejected_before_callback(self):
        relay = {"event": "session", "mode": "relay"}
        request = record(direction="client_to_target")
        response = dict(record(direction="target_to_client"), source=request["destination"],
                        destination=request["source"])
        mismatches = [(relay, record()), (dict(relay, mode="capture"), request)]
        for row in (request, response):
            mismatches.append((dict(relay, client="192.168.1.21"), row))
            mismatches.append((dict(relay, target=["192.168.1.50", 3075]), row))
            mismatches.append((dict(relay, target=["192.168.1.48", 3074]), row))
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            for fields in ({"mode": "unknown"}, {"mode": None}, {"client": "invalid"}, {"client": 1},
                           {"target": "invalid"}, {"target": ["192.168.1.50", True]}):
                with self.subTest(fields=fields):
                    path = self.write_trace(temp, "bad.jsonl", [dict(relay, **fields)])
                    with self.assertRaisesRegex(ValueError, r"bad\.jsonl:1:"):
                        analyze.load_trace(path)
            for session, row in mismatches:
                with self.subTest(session=session, row=row):
                    path = self.write_trace(temp, "bad.jsonl", [session, row])
                    with self.assertRaisesRegex(ValueError, r"bad\.jsonl:2:"):
                        analyze.load_trace(path, on_datagram=lambda *_: self.fail("unvalidated datagram"))

    def test_invalid_summary_fields_are_rejected_with_line_number(self):
        invalid = [
            {"reason": "unrecognized"}, {"stop_reason": None}, {"reason": "duration", "stop_reason": "max_frames"},
            {"packets": -1}, {"frames_examined": True}, {"network_errors": 2**64},
            {"dropped_rate": 1.5}, {"bytes_forwarded": "2"}, {"client_ports_pinned": False},
            {"dropped_before_discovery": -1},
        ]
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            for fields in invalid:
                with self.subTest(fields=fields):
                    path = self.write_trace(temp, "bad.jsonl", [record(), {"event": "summary", **fields}])
                    with self.assertRaisesRegex(ValueError, r"bad\.jsonl:2: .*summary"):
                        analyze.load_trace(path)

    def test_malformed_records_are_rejected_with_line_number(self):
        mutations = [
            {"payload_b64": "%%%"}, {"payload_b64": "\u00e9"},
            {"payload_b64": base64.b64encode(bytes(65508)).decode("ascii")},
            {"timestamp_ns": True}, {"timestamp_ns": -1}, {"timestamp_ns": 2**64}, {"timestamp_ns": 10**4000},
            {"direction": "forged"}, {"source": ["invalid", 3074]},
            {"destination": ["192.168.1.50", 65536]}, {"source": ["192.168.1.20", True]},
        ]
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            for mutation in mutations:
                with self.subTest(mutation=list(mutation)):
                    item = record()
                    item.update(mutation)
                    path = self.write_trace(temp, "bad.jsonl", [{"event": "session"}, item])
                    with self.assertRaisesRegex(ValueError, r"bad\.jsonl:2:"):
                        analyze.load_trace(path)

    def test_non_object_oversized_and_recursive_records_are_rejected(self):
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            path = Path(temp) / "bad.jsonl"
            for content in (b"[]\n", b"{invalid}\n", b"x" * (analyze.MAX_LINE_BYTES + 1), b"[" * 2000 + b"]" * 2000):
                with self.subTest(length=len(content)):
                    path.write_bytes(content)
                    with self.assertRaisesRegex(ValueError, r"bad\.jsonl:1:"):
                        analyze.load_trace(path)


if __name__ == "__main__":
    unittest.main()
