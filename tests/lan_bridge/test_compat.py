import base64
from concurrent.futures import ThreadPoolExecutor
import contextlib
from dataclasses import replace
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from tools.lan_bridge import compat


CONSOLE = "192.168.5.11"
HOST = "192.168.5.18"
BROADCAST = "192.168.5.63"
DEVICE = CONSOLE + "/26"
QUERY = b"\xff\xff\xff\xffgetinfo dummy-nonce"
ANSWER = b"\xff\xff\xff\xffinfoResponse\nprivate-test-string"
FRAMED = bytes((0, 4)) + b"\xff" * 4 + b"2getinfo xxx" + b"ZZ"


def packet(data=QUERY, src=CONSOLE, dst=BROADCAST, sport=4000, dport=5000, direction="observed"):
    return {"event": "datagram", "direction": direction, "source": [src, sport],
            "destination": [dst, dport], "timestamp_ns": 10,
            "payload_b64": base64.b64encode(data).decode("ascii")}


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2])
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.device = compat.lan_interface(DEVICE)

    def journal(self, rows, name="private.jsonl"):
        path = self.root / name
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return str(path)

    def capture(self, *rows, name="private.jsonl"):
        return self.journal([{"event": "session", "mode": "capture"}, *rows,
                             {"event": "summary", "stop_reason": "duration", "packets": len(rows)}], name)

    def cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(0, compat.main(args))
        for secret in (CONSOLE, HOST, "dummy-nonce", "private-test-string", "private.jsonl",
                       "xxx", FRAMED.hex(), base64.b64encode(FRAMED).decode("ascii")):
            self.assertNotIn(secret, output.getvalue())
        return json.loads(output.getvalue())

    def test_only_console_discovery_on_its_actual_subnet_counts(self):
        path = self.capture(packet(), packet(dst="255.255.255.255", sport=4001),
                            packet(dst="192.168.5.255", dport=5500), packet(src=HOST, dport=5500),
                            packet(dst=HOST, dport=5500), packet(b"unrelated", dport=5600))
        report = compat.discovery(self.device, path)
        self.assertEqual(report["candidate_port"], 5000)
        self.assertEqual(report["source_port_count"], 2)
        self.assertEqual(report["queries"], {"getinfo": 2})
        self.assertEqual(report["other_broadcasts"], 1)
        self.assertTrue(compat.matches_discovery(QUERY + b"-new", report))
        self.assertFalse(compat.matches_discovery(ANSWER, report))
        self.assertFalse(compat.matches_discovery(b"unrelated", report))

    def test_framed_observations_are_separate_from_plain_queries_and_protocols(self):
        search = self.capture(packet(FRAMED), packet(FRAMED, dst="255.255.255.255"),
                              packet(FRAMED, dport=5001), packet(FRAMED, src=HOST),
                              packet(FRAMED, dst=HOST), packet(b"unrelated"))
        idle = self.capture(packet(FRAMED), packet(FRAMED, src=HOST), packet(FRAMED, dst=HOST),
                            name="idle.jsonl")
        pc = self.capture(packet(QUERY + b"\\protocol\\10\\"), name="pc.jsonl")
        with patch("socket.socket", side_effect=AssertionError("unexpected network operation")):
            report = self.cli("discover", "--ps5", DEVICE, search, "--idle", idle, "--t5", DEVICE, pc)
        ps5 = report["ps5"]
        self.assertEqual(ps5["framed_queries"], {"getinfo": 3})
        self.assertEqual(ps5["framed_destination_ports"], {"5000": 2, "5001": 1})
        self.assertEqual(ps5["idle_framed_queries"], {"getinfo": 1})
        self.assertEqual(ps5["queries"], {})
        self.assertEqual(ps5["destination_ports"], {})
        self.assertEqual(ps5["other_broadcasts"], 1)
        self.assertIsNone(ps5["candidate_port"])
        self.assertNotIn("idle_framed_queries", report["t5"])
        self.assertEqual(report["t5"]["framed_queries"], {})
        comparison = report["ps5_vs_t5"]
        self.assertEqual(comparison["shared_query_names_including_framed"], ["getinfo"])
        self.assertEqual(comparison["shared_query_names"], [])
        self.assertEqual(comparison["visible_protocol_by_query"], {})

    def test_framed_packets_cannot_qualify_or_start_a_bridge(self):
        path = self.capture(packet(FRAMED), packet(FRAMED))
        profile = compat.discovery(self.device, path)
        self.assertIsNone(profile["candidate_port"])
        self.assertFalse(compat.matches_discovery(QUERY, profile))
        self.assertFalse(compat.matches_discovery(FRAMED, {"queries": {"getinfo": 2}}))
        with patch.object(compat.relay, "run_relay") as run, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as exc:
                compat.main(["bridge", "--ps5", DEVICE, path, "--target", HOST, "--target-port", "5500",
                             "--output", str(self.root / "ignored.jsonl")])
            self.assertEqual(exc.exception.code, 2)
            run.assert_not_called()
        mixed = self.capture(packet(), packet(FRAMED), packet(FRAMED))
        self.assertIsNone(compat.discovery(self.device, mixed)["candidate_port"])

    def test_no_routing_guess_on_incomplete_ambiguous_or_unknown_input(self):
        for rows in ([], [packet()], [packet(), packet(), packet(dport=5001)],
                     [packet(), packet(QUERY.replace(b"getinfo", b"getstatus"))],
                     [packet(dport=80)] * 2, [packet(ANSWER)] * 2, [packet(b"opaque")] * 3):
            with self.subTest(rows=len(rows)):
                self.assertIsNone(compat.discovery(self.device, self.capture(*rows))["candidate_port"])
        for tail in ([], [{"event": "summary", "packets": 3, "stop_reason": "duration"}]):
            profile = compat.discovery(self.device, self.journal([packet(), packet(), *tail]))
            self.assertFalse(profile["capture_counts_consistent"])
            self.assertIsNone(profile["candidate_port"])
        for reason in ("max_bytes", "max_packets", "max_frames", "interrupted"):
            path = self.journal([{"event": "session", "mode": "capture"}, packet(), packet(),
                                 {"event": "summary", "packets": 2, "stop_reason": reason}])
            self.assertIsNone(compat.discovery(self.device, path)["candidate_port"])

    def test_steam_and_t5_references_are_independent_offline_observations(self):
        def search(number):
            return packet(QUERY + b"\\protocol\\" + number + b"\\")
        ps5 = self.capture(search(b"10"), search(b"10"))
        t5 = self.capture(search(b"11"), name="t5.jsonl")
        steam = self.capture(search(b"10"), name="steam.jsonl")
        with patch.object(compat.relay, "run_relay", side_effect=AssertionError):
            result = self.cli("discover", "--ps5", DEVICE, ps5, "--t5", DEVICE, t5,
                              "--steam", DEVICE, steam)
        self.assertEqual(result["ps5_vs_steam"]["visible_protocol_by_query"], {"getinfo": "same"})
        self.assertEqual(result["ps5_vs_t5"]["visible_protocol_by_query"], {"getinfo": "different"})
        self.assertNotIn("compatible", result)

    def test_idle_control_disqualifies_background_and_never_admits_unknown_messages(self):
        unknown = packet(b"opaque", dport=5555)
        path = self.capture(packet(), packet(), unknown, unknown)
        idle = self.capture(packet(b"background"), name="idle.jsonl")
        report = self.cli("discover", "--ps5", DEVICE, path, "--idle", idle)["ps5"]
        self.assertTrue(report["candidate_seen_while_idle"])
        self.assertIsNone(report["candidate_port"])
        self.assertEqual(report["repeated_ports_absent_while_idle"], [5555])
        idle = self.capture(unknown, name="idle.jsonl")
        report = compat.discovery(self.device, path, idle=idle)
        self.assertEqual(report["candidate_port"], 5000)
        self.assertEqual(report["repeated_ports_absent_while_idle"], [5000])
        with self.assertRaises(ValueError):
            compat.discovery(self.device, path, idle=self.journal([], name="empty.jsonl"))

    def test_capture_filter_must_match_the_selected_device_and_prefix(self):
        session = {"event": "session", "mode": "capture", "hosts": [CONSOLE], "broadcast_prefix": 26}
        summary = {"event": "summary", "stop_reason": "duration", "packets": 2}
        path = self.journal([session, packet(), packet(), summary])
        self.assertEqual(compat.discovery(self.device, path)["candidate_port"], 5000)
        for address in (HOST + "/26", CONSOLE + "/24"):
            with self.assertRaises(ValueError):
                compat.discovery(compat.lan_interface(address), path)
        with self.assertRaises(ValueError):
            compat.discovery(self.device, path, idle=self.capture(name="idle.jsonl"))

    def test_protocol_fields_from_other_queries_do_not_establish_a_match(self):
        extra = QUERY.replace(b"getinfo", b"getstatus") + b"\\protocol\\10\\"
        ps5 = self.capture(packet(), packet(extra))
        t5 = self.capture(packet(QUERY + b"\\protocol\\10\\"), name="t5.jsonl")
        result = self.cli("discover", "--ps5", DEVICE, ps5, "--t5", DEVICE, t5)
        self.assertEqual(result["ps5_vs_t5"]["visible_protocol_by_query"], {"getinfo": "unknown"})

    def test_only_explicit_same_subnet_host_with_observed_listen_port(self):
        path = self.capture(packet(), packet())
        args = ["bridge", "--ps5", DEVICE, path, "--output", str(self.root / "new.jsonl")]
        with patch.object(compat.relay, "run_relay") as run, contextlib.redirect_stderr(io.StringIO()):
            for addr in [CONSOLE, BROADCAST, "192.168.5.0", "192.168.5.64", "10.1.1.4", "8.8.8.8"]:
                with self.assertRaises(SystemExit):
                    compat.main(args + ["--target", addr, "--target-port", "5500"])
            with self.assertRaises(SystemExit):
                compat.main(args + ["--target", HOST, "--target-port", "53"])
            run.assert_not_called()
            with patch.object(compat, "relay_report", return_value={"stage": "no_client_traffic"}):
                self.cli(*args, "--target", HOST, "--target-port", "5500", "--max-client-ports", "2")
            config = run.call_args.args[0]
            self.assertEqual((config.client, config.target, config.listen_port, config.target_port,
                              config.max_client_ports), (CONSOLE, HOST, 5000, 5500, 2))
            self.capture(packet(dport=5000))
            with self.assertRaises(SystemExit):
                compat.main(args + ["--target", HOST, "--target-port", "5500"])
            run.assert_called_once()

    def test_bad_device_addresses(self):
        for value in (CONSOLE, "192.168.5.0/26", BROADCAST + "/26", "10.1.1.1/4",
                      "8.8.8.8/24", "localhost/24", "::1/128"):
            with self.assertRaises(ValueError):
                compat.lan_interface(value)

    def test_only_match_responses_on_the_same_flow_after_the_request(self):
        query = packet(dst=HOST, direction="client_to_target")
        other = packet(b"opaque", dst=HOST, sport=4001, direction="client_to_target")
        answer = packet(ANSWER, HOST, CONSOLE, 5000, 4000, "target_to_client")
        unrelated = packet(ANSWER, HOST, CONSOLE, 5000, 4001, "target_to_client")
        rows = [query, other, unrelated]
        result = self.cli("report", self.journal(rows))
        self.assertEqual(result["stage"], "two_way_udp")
        self.assertEqual(result["subsequent_response_names"], {})
        self.assertIn("missing_or_inconsistent_summary", result["issues"])
        rows += [answer, {"event": "summary", "reason": "packet_limit", "client_ports_pinned": 2,
                          "client_to_target": 2, "target_to_client": 2, "dropped_new_endpoint": 1,
                          "bytes_forwarded": len(QUERY) + len(b"opaque") + 2 * len(ANSWER)}]
        result = self.cli("report", self.journal(rows))
        self.assertEqual(result["stage"], "discovery_response_observed")
        self.assertEqual(result["issues"], ["client_port_limit", "transport_limit"])
        self.assertEqual(result["subsequent_response_names"], {"inforesponse": 1})
        self.assertEqual(compat.relay_report(self.journal([answer, query]))["stage"], "two_way_udp")

    def test_capture_and_relay_cannot_be_confused(self):
        with self.assertRaises(ValueError):
            compat.relay_report(self.capture(packet()))
        path = self.journal([packet(dst=HOST, direction="client_to_target")])
        with self.assertRaises(ValueError):
            compat.discovery(self.device, path)

    def test_from_passive_profile_to_live_loopback_and_offline_report(self):
        client = self.enter_socket("127.0.0.1")
        host = self.enter_socket("127.0.0.2")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            listen = probe.getsockname()
        search = packet(src=listen[0], dst="127.255.255.255", dport=listen[1])
        path = self.capture(search, search)
        journal = str(self.root / "trial.jsonl")
        live_query = QUERY + b"-new"
        real_relay = compat.relay.run_relay

        def respond():
            payload, upstream = host.recvfrom(1024)
            host.sendto(ANSWER, upstream)
            return payload

        def run_two_packets(config, ready_callback, accept_initial):
            def start(bound):
                self.assertEqual(bound, listen)
                ready_callback(bound)
                client.sendto(b"not a search", bound)
                client.sendto(live_query, bound)
            return real_relay(replace(config, max_packets=2), ready_callback=start,
                              accept_initial=accept_initial)

        with ThreadPoolExecutor(max_workers=1) as pool, contextlib.redirect_stderr(io.StringIO()):
            observed = pool.submit(respond)
            with patch.object(compat.relay, "run_relay", side_effect=run_two_packets):
                result = self.cli("bridge", "--ps5", listen[0] + "/8", path,
                                  "--target", host.getsockname()[0], "--target-port", str(host.getsockname()[1]),
                                  "--duration", "3", "--output", journal)
            self.assertEqual(observed.result(), live_query)
        self.assertEqual(client.recvfrom(1024), (ANSWER, listen))
        self.assertEqual(result["summary"]["dropped_before_discovery"], 1)
        self.assertEqual(result["stage"], "discovery_response_observed")
        self.assertEqual(result["issues"], ["dropped_before_discovery", "transport_limit"])
        self.assertEqual(self.cli("report", journal), result)

    def enter_socket(self, ip):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(sock.close)
        sock.bind((ip, 0))
        sock.settimeout(3)
        return sock


if __name__ == "__main__":
    unittest.main()
