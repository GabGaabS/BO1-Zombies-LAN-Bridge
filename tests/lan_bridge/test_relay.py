import base64
import json
import os
from pathlib import Path
import socket
import stat
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "lan_bridge"))
from relay import RelayConfig, _RateLimit, run_relay


class RelayTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(__file__).resolve().parents[2]
        self.directory = tempfile.TemporaryDirectory(prefix=".relay-test-", dir=workspace)
        self.assertEqual(workspace, Path(self.directory.name).resolve().parent)
        self.addCleanup(self.directory.cleanup)
        self.trace = Path(self.directory.name) / "trace.jsonl"
        self.target = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.target.bind(("127.0.0.1", 0))
        self.target.settimeout(1)
        self.addCleanup(self.target.close)

    def start(self, *, accept_initial=None, **overrides):
        values = dict(client="127.0.0.1", target="127.0.0.1", output=self.trace,
                      listen_port=0, target_port=self.target.getsockname()[1], duration=2)
        values.update(overrides)
        ready = threading.Event()
        stop = threading.Event()
        result = {}

        def worker():
            try:
                result["summary"] = run_relay(RelayConfig(**values), stop,
                    lambda bound: (result.update(bound=bound), ready.set()), accept_initial=accept_initial)
            except BaseException as exc:
                result["exception"] = exc
                ready.set()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self.addCleanup(lambda: (stop.set(), thread.join(3)))
        self.assertTrue(ready.wait(2), "relay did not become ready")
        if "exception" in result:
            raise result["exception"]
        return result, stop, thread

    def client(self, address="127.0.0.1"):
        client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        client.bind((address, 0))
        client.settimeout(1)
        self.addCleanup(client.close)
        return client

    def records(self):
        return [json.loads(line) for line in self.trace.read_text(encoding="utf-8").splitlines()]

    def test_round_trip_preserves_binary_payload_and_stops_at_packet_limit(self):
        result, _, thread = self.start(max_packets=2)
        client = self.client()
        request = b"\xff\xff\xff\xffdiagnostic-echo\x00\x80\n"
        client.sendto(request, result["bound"])
        received, relay_address = self.target.recvfrom(65535)
        self.assertEqual(request, received)
        response = b"\x00\x01\xffreply\x00"
        self.target.sendto(response, relay_address)
        received, source = client.recvfrom(65535)
        self.assertEqual(response, received)
        self.assertEqual(result["bound"], source)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual("packet_limit", result["summary"]["reason"])
        records = self.records()
        self.assertEqual("127.0.0.1", records[0]["upstream"][0])
        self.assertGreater(records[0]["upstream"][1], 0)
        datagrams = [row for row in records if row["event"] == "datagram"]
        self.assertEqual([request, response], [base64.b64decode(row["payload_b64"]) for row in datagrams])
        self.assertEqual(["client_to_target", "target_to_client"], [row["direction"] for row in datagrams])
        self.assertTrue(all(isinstance(row["timestamp_ns"], int) for row in datagrams))
        self.assertEqual("summary", records[-1]["event"])

    def test_client_source_port_stays_pinned(self):
        result, stop, thread = self.start()
        original = self.client()
        other = self.client()
        original.sendto(b"first", result["bound"])
        self.assertEqual(b"first", self.target.recvfrom(65535)[0])
        other.sendto(b"takeover", result["bound"])
        original.sendto(b"second", result["bound"])
        self.assertEqual(b"second", self.target.recvfrom(65535)[0])
        stop.set()
        thread.join(2)
        self.assertEqual(1, result["summary"]["dropped_new_endpoint"])
        self.assertEqual(1, result["summary"]["client_ports_pinned"])
        self.assertEqual(1, self.records()[0]["max_client_ports"])

    def test_initial_filter_only_runs_until_first_accepted_client_port(self):
        seen = []

        def discovery(payload):
            seen.append(payload)
            return payload == b"discovery"

        result, _, thread = self.start(accept_initial=discovery, max_client_ports=2, max_packets=3)
        rejected, lobby, game = self.client(), self.client(), self.client()
        bound = result["bound"]
        rejected.sendto(b"unrelated", bound)
        lobby.sendto(b"discovery", bound)
        self.assertEqual(b"discovery", self.target.recvfrom(65535)[0])
        lobby.sendto(b"follow-up", bound)
        self.assertEqual(b"follow-up", self.target.recvfrom(65535)[0])
        game.sendto(b"\x00\xff", bound)
        self.assertEqual(b"\x00\xff", self.target.recvfrom(65535)[0])
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual([b"unrelated", b"discovery"], seen)
        self.assertEqual(1, result["summary"]["dropped_before_discovery"])
        self.assertEqual(2, result["summary"]["client_ports_pinned"])
        self.assertEqual("packet_limit", result["summary"]["reason"])
        pins = [row["source"] for row in self.records() if row["event"] == "client_pinned"]
        self.assertEqual([list(lobby.getsockname()), list(game.getsockname())], pins)

    def test_interleaved_ports_have_distinct_upstreams_and_share_packet_limit(self):
        result, _, thread = self.start(max_client_ports=2, max_packets=6)
        lobby, game, extra = self.client(), self.client(), self.client()
        bound = result["bound"]
        lobby.sendto(b"lobby", bound)
        payload, lobby_upstream = self.target.recvfrom(65535)
        self.assertEqual(b"lobby", payload)
        game.sendto(b"game", bound)
        payload, game_upstream = self.target.recvfrom(65535)
        self.assertEqual(b"game", payload)
        self.assertNotEqual(lobby_upstream, game_upstream)

        extra.sendto(b"over limit", bound)
        lobby.sendto(b"still here", bound)
        self.assertEqual((b"still here", lobby_upstream), self.target.recvfrom(65535))
        extra.sendto(b"unrelated", game_upstream)
        self.target.sendto(b"game reply", game_upstream)
        self.target.sendto(b"lobby reply", lobby_upstream)
        self.assertEqual((b"lobby reply", bound), lobby.recvfrom(65535))
        self.assertEqual((b"game reply", bound), game.recvfrom(65535))
        game.sendto(b"last", bound)
        self.assertEqual((b"last", game_upstream), self.target.recvfrom(65535))
        thread.join(2)
        self.assertFalse(thread.is_alive())
        summary = result["summary"]
        self.assertEqual("packet_limit", summary["reason"])
        self.assertEqual(2, summary["client_ports_pinned"])
        self.assertEqual(1, summary["dropped_new_endpoint"])
        self.assertEqual(4, summary["client_to_target"])
        self.assertEqual(2, summary["target_to_client"])

        records = self.records()
        self.assertEqual(2, records[0]["max_client_ports"])
        self.assertEqual(list(lobby_upstream), records[0]["upstream"])
        self.assertEqual(summary, {k: v for k, v in records[-1].items() if k not in ("event", "timestamp_ns")})
        pins = [row for row in records if row["event"] == "client_pinned"]
        self.assertEqual(2, len(pins))
        routes = {lobby.getsockname(): lobby_upstream, game.getsockname(): game_upstream}
        self.assertEqual(routes, {tuple(row["source"]): tuple(row["upstream"]) for row in pins})
        datagrams = [row for row in records if row["event"] == "datagram"]
        self.assertEqual(6, len(datagrams))
        for row in datagrams:
            endpoint = row["source"] if row["direction"] == "client_to_target" else row["destination"]
            self.assertEqual(routes[tuple(endpoint)], tuple(row["upstream"]))

    def test_byte_budget_is_shared_across_ports_and_directions(self):
        result, _, thread = self.start(max_client_ports=2, max_bytes=5)
        first, second = self.client(), self.client()
        first.sendto(b"ab", result["bound"])
        self.assertEqual(b"ab", self.target.recvfrom(65535)[0])
        second.sendto(b"cd", result["bound"])
        payload, upstream = self.target.recvfrom(65535)
        self.assertEqual(b"cd", payload)
        self.target.sendto(b"ef", upstream)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual("byte_limit", result["summary"]["reason"])
        self.assertEqual(4, result["summary"]["bytes_forwarded"])
        self.assertEqual(0, result["summary"]["target_to_client"])

    def test_rejected_datagrams_do_not_pin_ports_or_reset_rate_limit(self):
        result, _, thread = self.start(max_client_ports=2, packets_per_second=1,
                                       duration=0.5, max_payload=4)
        first, second = self.client(), self.client()
        first.sendto(b"oversize", result["bound"])
        second.sendto(b"pass", result["bound"])
        self.assertEqual(b"pass", self.target.recvfrom(65535)[0])
        first.sendto(b"drop", result["bound"])
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual("duration", result["summary"]["reason"])
        self.assertEqual(1, result["summary"]["dropped_oversize"])
        self.assertEqual(1, result["summary"]["dropped_rate"])
        self.assertEqual(1, result["summary"]["client_ports_pinned"])
        self.assertEqual(1, result["summary"]["client_to_target"])
        pins = [row["source"] for row in self.records() if row["event"] == "client_pinned"]
        self.assertEqual([list(second.getsockname())], pins)

    def test_rejects_a_different_client_ip(self):
        result, stop, thread = self.start(client="127.0.0.2", max_client_ports=4)
        wrong = self.client()
        right = self.client("127.0.0.2")
        wrong.sendto(b"wrong", result["bound"])
        right.sendto(b"right", result["bound"])
        self.assertEqual(b"right", self.target.recvfrom(65535)[0])
        stop.set()
        thread.join(2)
        self.assertEqual(1, result["summary"]["dropped_wrong_client"])

    def test_connected_backend_rejects_unrelated_sender(self):
        result, stop, thread = self.start()
        client = self.client()
        client.sendto(b"hello", result["bound"])
        _, upstream_address = self.target.recvfrom(65535)
        attacker = self.client()
        attacker.sendto(b"unrelated", upstream_address)
        self.target.sendto(b"valid", upstream_address)
        self.assertEqual(b"valid", client.recvfrom(65535)[0])
        stop.set()
        thread.join(2)
        self.assertEqual(1, result["summary"]["target_to_client"])

    def test_oversize_payload_is_not_forwarded(self):
        result, stop, thread = self.start(max_payload=4)
        client = self.client()
        client.sendto(b"oversize", result["bound"])
        client.sendto(b"okay", result["bound"])
        self.assertEqual(b"okay", self.target.recvfrom(65535)[0])
        stop.set()
        thread.join(2)
        self.assertEqual(1, result["summary"]["dropped_oversize"])

    def test_byte_limit_stops_before_forwarding_excess(self):
        result, _, thread = self.start(max_bytes=3)
        client = self.client()
        client.sendto(b"four", result["bound"])
        thread.join(2)
        self.assertEqual("byte_limit", result["summary"]["reason"])
        self.assertEqual(0, result["summary"]["client_to_target"])
        self.assertFalse(any(row["event"] == "datagram" for row in self.records()))

    def test_duration_stops_an_idle_relay(self):
        result, _, thread = self.start(duration=0.15)
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual("duration", result["summary"]["reason"])

    @unittest.skipIf(os.name == "nt", "Unix permission mode is not supported by Windows")
    def test_trace_is_private_on_unix(self):
        result, _, thread = self.start(duration=0.05)
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual("duration", result["summary"]["reason"])
        self.assertEqual(0o600, stat.S_IMODE(self.trace.stat().st_mode))

    def test_refuses_to_overwrite_existing_trace(self):
        self.trace.write_text("keep this", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            run_relay(RelayConfig(client="127.0.0.1", target="127.0.0.1", output=self.trace,
                                 listen_port=0, target_port=self.target.getsockname()[1]))
        self.assertEqual("keep this", self.trace.read_text(encoding="utf-8"))

    def test_rejects_public_addresses_and_invalid_limits(self):
        for override in (dict(client="8.8.8.8"), dict(target="224.0.0.1"),
                         dict(duration=3601), dict(duration=float("nan")),
                         dict(max_client_ports=0), dict(max_client_ports=5),
                         dict(max_client_ports=1.5), dict(max_client_ports=True),
                         dict(max_packets=0), dict(max_bytes=0), dict(packets_per_second=0)):
            values = dict(client="127.0.0.1", target="127.0.0.1", output=self.trace,
                          listen_port=0, target_port=self.target.getsockname()[1])
            values.update(override)
            with self.subTest(override=override), self.assertRaises(ValueError):
                RelayConfig(**values).validate()

    def test_packet_rate_has_bounded_burst_and_refills(self):
        limit = _RateLimit(2, 10.0)
        self.assertTrue(limit.accepts(10.0))
        self.assertTrue(limit.accepts(10.0))
        self.assertFalse(limit.accepts(10.0))
        self.assertFalse(limit.accepts(10.25))
        self.assertTrue(limit.accepts(10.5))
        self.assertFalse(limit.accepts(10.5))
        self.assertTrue(limit.accepts(100.0))
        self.assertTrue(limit.accepts(100.0))
        self.assertFalse(limit.accepts(100.0))


if __name__ == "__main__":
    unittest.main()
