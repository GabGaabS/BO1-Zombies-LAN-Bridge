"""Private party diagnostics using mocks and ephemeral loopback sockets only."""

import io
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import MagicMock, call, patch

from tools.lan_bridge import discovery, kino, party_link, private_lobby, route_preview


class PrivateLobbyTests(unittest.TestCase):
    def test_reserved_sender_belongs_to_selector_and_must_start_empty(self):
        endpoint, sender = MagicMock(), MagicMock()
        endpoint.getsockname.return_value = ("192.168.22.23", 59011)
        sender.family, sender.type = socket.AF_INET, socket.SOCK_DGRAM
        sender.getsockname.return_value = ("127.0.0.1", 51002)
        sender.getpeername.side_effect = OSError("not connected")
        first = b"\x01\x02" + bytes(14)

        def relay():
            return private_lobby.relay_session(
                endpoint, ("192.168.22.99", 3074), first, time.monotonic() + 30,
                headers=True, owner_check=lambda: None, allow_retries=True, observer_socket=sender)

        with patch.object(private_lobby.select, "select", return_value=([sender], [], [])):
            with self.assertRaisesRegex(ValueError, "before the first send"):
                relay()
        sender.sendto.assert_not_called()
        with patch.object(private_lobby.select, "select", return_value=([], [], [])):
            report = relay()
        sender.sendto.assert_called_once_with(first, ("127.0.0.1", 3074))
        sender.bind.assert_not_called()
        sender.close.assert_not_called()
        self.assertEqual(report["to_pc"], [16])
        sender.getpeername.side_effect = None
        sender.getpeername.return_value = ("127.0.0.1", 3074)
        with self.assertRaisesRegex(ValueError, "unconnected"):
            relay()
        sender.getsockname.return_value = ("0.0.0.0", 51002)
        with self.assertRaisesRegex(ValueError, "observer source"):
            relay()

    def test_loopback_counts_another_real_udp_port_without_forwarding_or_retargeting(self):
        # A synthetic host and a synthetic client. Redirect the fixed game port
        # to an ephemeral local port, including when a real game is running.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as gateway, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            for sock in (gateway, game, other, client):
                sock.bind(("127.0.0.1", 0))
                sock.settimeout(2)
            source = ("127.0.0.1", 3074)
            start = b"\x01\x02" + bytes(14)
            reply = b"\x02\x02" + bytes(36)
            test = self

            class LocalChannel(socket.socket):
                def sendto(self, packet, address):
                    test.assertEqual(address, ("127.0.0.1", 3074))
                    return super().sendto(packet, game.getsockname())

                def recvfrom(self, size):
                    data, peer = super().recvfrom(size)
                    return data, source if peer == game.getsockname() else peer

            class ClientPort:
                fileno = gateway.fileno
                getsockname = gateway.getsockname

                def sendto(self, data, target):
                    test.assertEqual(target, source)
                    return gateway.sendto(data, client.getsockname())

                def recvfrom(self, size):
                    data, sender = gateway.recvfrom(size)
                    test.assertEqual(sender, client.getsockname())
                    return data, source

            def exchange():
                data, peer = game.recvfrom(1024)
                self.assertEqual(data, start)
                self.assertNotEqual(peer, gateway.getsockname())
                other.sendto(b"\x02\x02" + b"x" * 36, peer)
                game.sendto(reply, peer)
                self.assertEqual(client.recvfrom(1024), (reply, gateway.getsockname()))
                client.sendto(b"next", gateway.getsockname())
                self.assertEqual(game.recvfrom(1024), (b"next", peer))
                game.sendto(b"answer", peer)
                self.assertEqual(client.recvfrom(1024), (b"answer", gateway.getsockname()))

            with ThreadPoolExecutor(max_workers=1) as pool, \
                    patch.object(private_lobby.socket, "socket", LocalChannel):
                result = pool.submit(exchange)
                report = private_lobby.relay_session(
                    ClientPort(), source, start, time.monotonic() + 1,
                    headers=True, owner_check=lambda: None)
                result.result(timeout=3)
            self.assertEqual(report["to_pc"], [16, 4])
            self.assertEqual(report["to_console"], [38, 6])
            self.assertEqual(report["transport"]["host_received"], 2)
            self.assertEqual(report["transport"]["host_other_port"], 1)
            self.assertEqual(report["transport"]["other_ports"], {"other": 1})

    @patch.dict("os.environ", SSH_CONNECTION="192.168.10.3 50000 192.168.10.8 22")
    @patch.object(private_lobby, "verify_client")
    @patch.object(kino, "check_route", return_value=("192.168.10.2", 17476))
    @patch.object(route_preview, "diagnostic_window", return_value={})
    def test_remote_discovery_advertises_the_bridge_and_forwards_only_to_the_pc(self, window, route, verify):
        opts = dict(ssh_host=True, headers=True, relay=True, local_interface=True,
                    expected_local="192.168.10.3")
        report = private_lobby.run("192.168.10.2/24", **opts)
        self.assertEqual(report["mode"], "ssh_relay")
        self.assertNotIn("192.168.", str(report))
        self.assertEqual(window.call_args.kwargs["expected_local"], "192.168.10.8")
        with patch.object(private_lobby, "relay_session") as relay:
            window.call_args.kwargs["private_relay"](object(), route.return_value, b"", 0)
            self.assertEqual(relay.call_args.kwargs["ssh_device"],
                             (private_lobby.compat.lan_interface("192.168.10.2/24"), "192.168.10.3"))
        with self.assertRaises(ValueError):
            private_lobby.run("192.168.10.2/24", **{**opts, "expected_local": "192.168.10.7"})
        window.assert_called_once()

    def test_ssh_route_only_allows_the_checked_host_on_the_console_network(self):
        device = private_lobby.compat.lan_interface("192.168.10.2/24")
        pc = "192.168.10.3"
        for value in ("", "192.168.11.3 50000 192.168.10.8 22", "192.168.10.3 50000 192.168.11.8 22",
                      "192.168.10.3 50000 192.168.10.255 22", "192.168.10.3 50000 192.168.10.2 22",
                      "192.168.10.3 50000 192.168.10.3 22", "192.168.10.4 50000 192.168.10.8 22"):
            with patch.dict("os.environ", SSH_CONNECTION=value), self.assertRaises(ValueError):
                private_lobby.ssh_route(device, pc)
        opts = dict(ssh_host=True, headers=True, relay=True, local_interface=True, expected_local=pc)
        for extra in (dict(lan_host=True), dict(extended_trial=True), dict(players=2), dict(log=Path("unused"))):
            with self.assertRaises(ValueError):
                private_lobby.run(device, **opts, **extra)

    @patch.dict("os.environ", SSH_CONNECTION="192.168.10.3 50000 192.168.10.8 22")
    @patch.object(private_lobby, "verify_client")
    def test_ssh_relay_filters_both_peers_and_keeps_the_session_opaque(self, verify):
        device = private_lobby.compat.lan_interface("192.168.10.2/24")
        host, console = ("192.168.10.3", 3074), (str(device.ip), 3074)
        endpoint = MagicMock()
        endpoint.getsockname.return_value = ("192.168.10.8", 51002)
        request = b"\x01\x02" + bytes(14)
        reply = b"\x02\x02" + b"PRIVATE" + bytes(29)
        endpoint.recvfrom.side_effect = [(reply, ("192.168.10.8", 3074)), (reply, host)]
        ready = ([endpoint], [], [])
        options = dict(headers=True, local_interface=True, ssh_device=(device, host[0]))
        with patch.object(private_lobby.select, "select", side_effect=[ready, ready, ([], [], [])]):
            report = private_lobby.relay_session(endpoint, console, request, time.monotonic() + 15, **options)
        self.assertEqual(endpoint.sendto.call_args_list, [call(request, host), call(reply, console)])
        self.assertEqual(report["pc_route"], "ssh_peer")
        self.assertNotIn("PRIVATE", str(report))
        self.assertNotIn("192.168.", str(report))
        endpoint.getsockname.return_value = ("192.168.10.5", 51002)
        with self.assertRaises(ValueError):
            private_lobby.relay_session(endpoint, console, request, time.monotonic() + 15, **options)
        self.assertEqual(endpoint.sendto.call_count, 2)

    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    @patch.object(private_lobby.socket, "socket")
    def test_lan_settings_check_stays_on_loopback(self, sock, verify, ready):
        probe = sock.return_value.__enter__.return_value
        response = private_lobby.lobby.RESPONSE + b' "" "PRIVATE" "frontend" "zom" '
        probe.recv.return_value = response
        self.assertEqual(private_lobby.read_lan_settings(),
                         {"settings": "frontend_zombies", "bytes": len(response)})
        verify.assert_called_once_with()
        ready.assert_called_once_with()
        probe.connect.assert_called_once_with(("127.0.0.1", 28964))
        probe.send.assert_called_once_with(discovery.OOB + b"connectReq")
        probe.recv.side_effect = socket.timeout
        self.assertEqual(private_lobby.read_lan_settings(), {"settings": "timeout"})
        verify.side_effect = ValueError()
        with self.assertRaises(ValueError):
            private_lobby.read_lan_settings()
        self.assertEqual(probe.send.call_count, 2)

    @patch.object(private_lobby, "verify_client")
    @patch.object(private_lobby.time, "monotonic", return_value=0)
    @patch.object(private_lobby.socket, "socket")
    @patch.object(private_lobby.select, "select")
    def test_duplicate_status_uses_whole_datagram_without_reporting_it(self, select, sock, clock, verify):
        native = sock.return_value.__enter__.return_value
        endpoint = MagicMock()
        peer = ("192.168.10.2", 3074)
        first = bytes([1, 2]) + bytes(14)
        a = bytes([2, 2]) + bytes(36)
        b = bytes([3, 2]) + b"PRIVATE" + bytes(180)
        c = bytes([5, 2]) + bytes(13)
        native.recv.side_effect = [a, c, c]
        endpoint.recvfrom.side_effect = [(b, peer), (b[:-1] + b"x", peer)]
        select.side_effect = [([s], [], []) for s in (native, endpoint, native, endpoint, native)] + [([], [], [])]
        stats = private_lobby.relay_session(endpoint, peer, first, 40, headers=True)
        self.assertEqual([r["header"] for r in stats["headers"]], ["0102", "0202", "0302", "0502", "0302", "0502"])
        self.assertEqual([r["same_as_previous"] for r in stats["headers"]], [False] * 5 + [True])
        self.assertEqual([r.get("session_error") for r in stats["headers"]],
                         [None, None, None, "bad_security_id", None, "bad_security_id"])
        self.assertNotIn("PRIVATE", str(stats))
        self.assertNotIn(peer[0], str(stats))

    def test_t5_error_class_only_for_exact_pc_reply(self):
        frame = b"\x05\x02ABCD\x00PRIVATE!"
        def summarize(packet, direction="to_console"):
            return private_lobby.describe_header(packet, direction, 0, None)
        row = summarize(frame)
        self.assertEqual(row["session_error"], "bad_security_id")
        self.assertEqual(row, summarize(frame[:6] + bytes(9)))
        self.assertNotIn("PRIVATE", str(row))
        self.assertEqual(summarize(frame[:6] + b"\x01" + frame[7:])["session_error"], "unknown")
        self.assertNotIn("session_error", summarize(frame, "to_pc"))
        for packet in (frame[:-1], frame+b"!", b"\x04"+frame[1:], b"\x05\x03"+frame[2:]):
            self.assertNotIn("session_error", summarize(packet))

    @patch.object(private_lobby, "verify_client")
    def test_isolated_lan_host_never_relays_to_the_online_client(self, verify):
        source = ("192.168.10.2", 3074)
        endpoint = MagicMock()
        endpoint.getsockname.return_value = ("192.168.10.8", 51002)
        first = b"\x01\x02" + bytes(14)
        reply = b"\x02\x02" + bytes(36)
        lan = ("192.168.10.8", 3075)
        endpoint.recvfrom.side_effect = [(reply, ("192.168.10.8", 3074)), (reply, lan)]
        ready = ([endpoint], [], [])
        with patch.object(private_lobby.select, "select", side_effect=[ready, ready, ([], [], [])]):
            private_lobby.relay_session(endpoint, source, first, time.monotonic() + 15,
                                        headers=True, local_interface=True, lan_host=True)
        self.assertEqual(endpoint.sendto.call_args_list, [call(first, lan), call(reply, source)])
        self.assertIn(b"T5ZR-LAN", private_lobby.listing(endpoint.getsockname(), lan_host=True))
        with self.assertRaises(ValueError):
            private_lobby.run("192.168.10.2/24", direct=True, lan_host=True)

    @patch.object(private_lobby, "verify_client")
    def test_lan_game_port_is_exclusive_to_the_short_offline_trial(self, verify):
        source = ("192.168.10.2", 3074)
        endpoint = MagicMock()
        endpoint.getsockname.return_value = ("192.168.10.8", 51002)
        first = b"\x01\x02" + bytes(14)
        reply = b"\x02\x02" + bytes(36)
        game = ("192.168.10.8", 28964)
        endpoint.recvfrom.side_effect = [(reply, ("192.168.10.8", 3075)), (reply, game)]
        ready = ([endpoint], [], [])
        args = dict(headers=True, local_interface=True, lan_game_port=True)
        with self.assertRaises(ValueError):
            private_lobby.run("192.168.10.2/24", relay=True, expected_local=game[0], **args)
        with self.assertRaises(ValueError):
            private_lobby.relay_session(endpoint, source, first, time.monotonic() + 15, **args)
        with self.assertRaises(ValueError):
            private_lobby.relay_session(endpoint, source, first, time.monotonic() + 15,
                                        lan_host=True, extended_trial=True, **args)
        endpoint.sendto.assert_not_called()
        with patch.object(private_lobby.select, "select", side_effect=[ready, ready, ([], [], [])]):
            private_lobby.relay_session(endpoint, source, first, time.monotonic() + 15, lan_host=True, **args)
        self.assertEqual(endpoint.sendto.call_args_list, [call(first, game), call(reply, source)])

    def test_header_summary_discards_body_and_unknown_types(self):
        data = bytes([5, 2]) + b"PRIVATE"
        row = private_lobby.describe_header(data, "to_console", 75, data)
        self.assertEqual(row, {"direction": "to_console", "ms": 75, "size": 9,
                               "header": "0502", "same_as_previous": True})
        for data in (b"", b"x", b"private", bytes([5, 3]), bytes([7, 2])):
            row = private_lobby.describe_header(data, "to_pc", 8, None)
            self.assertEqual(row["header"], "other")
            self.assertFalse(row["same_as_previous"])
        with self.assertRaises(ValueError):
            private_lobby.run("192.168.10.2/24", headers=True)

    @patch.object(private_lobby, "verify_client")
    @patch.object(kino, "check_route", return_value=("192.168.10.2", 17476))
    @patch.object(private_lobby.socket, "socket")
    @patch.object(route_preview, "_listen", return_value="duration")
    @patch("sys.stderr", new_callable=io.StringIO)
    @patch("sys.stdout", new_callable=io.StringIO)
    def test_direct_announces_real_port_without_relay(self, stdout, stderr, listen, sock, route, verify):
        test = ("192.168.10.8", 3074)
        sock.return_value.__enter__.return_value.getsockname.return_value = (test[0], 51002)
        with self.assertRaises(ValueError):
            private_lobby.run("192.168.10.2/24", direct=True, relay=True)
        row = private_lobby.run("192.168.10.2/24", direct=True)
        self.assertEqual(listen.call_args.args[4], private_lobby.listing(test, direct=True))
        self.assertIn(b"T5ZR-direct", listen.call_args.args[4])
        self.assertNotIn("endpoint", listen.call_args.kwargs)
        self.assertFalse(row["session_observed"])
        self.assertEqual(stdout.getvalue(), "READY\n")
        self.assertNotIn(test[0], str(row))
        with self.assertRaises(ValueError):
            private_lobby.run("192.168.10.2/24", direct=True, expected_local="192.168.10.9")
        listen.assert_called_once()

    def test_player_count_and_native_version_use_the_same_route(self):
        for players in (1, 2, 3):
            address = ("192.168.10.8", 3074)
            host = private_lobby.listing(address, direct=True, players=players, native_version=True)
            console = private_lobby.listing(address, direct=True, players=players)
            self.assertEqual(console[:-2].replace(b"3145", b"3141"), host[:-2])
            for listing in (host, console, private_lobby.listing(address, players=players)):
                self.assertTrue(discovery.valid_lan_checksum(listing))
                info = discovery.describe(listing[:-2], framed=True)
                self.assertEqual((info["clients"], info["capacity"]), (players, 4))
                self.assertEqual(info["session"]["present"], ["hostaddr"])

    @patch.object(private_lobby, "verify_client")
    def test_no_full_or_unconfirmed_private_session(self, verify):
        for players in (0, 4, True, 1.0, "2", None):
            with self.assertRaises(ValueError):
                private_lobby.run("192.168.10.2/24", players=players)
        with self.assertRaises(ValueError):
            private_lobby.run("192.168.10.2/24", native_version=True)
        verify.assert_not_called()

    @patch.object(private_lobby, "verify_client")
    @patch.object(kino, "check_route", return_value=("192.168.10.2", 17476))
    @patch.object(private_lobby.socket, "socket")
    @patch.object(route_preview, "_listen", return_value="duration")
    @patch("sys.stdout", new_callable=io.StringIO)
    def test_two_pcs_and_short_relay_bind_before_ready(self, stdout, listen, sock, route, verify):
        udp = sock.return_value.__enter__.return_value
        udp.getsockname.return_value = ("192.168.10.8", 51002)
        with self.assertRaises(ValueError):
            private_lobby.run("192.168.10.2/24", relay=True, players=2, expected_local="192.168.10.9")
        self.assertEqual(stdout.getvalue(), "")
        udp.bind.assert_not_called()
        def watch(*args, **kwargs):
            self.assertEqual(stdout.getvalue(), "READY\n")
            self.assertEqual(discovery.describe(args[4][:-2], framed=True)["clients"], 2)
            self.assertTrue(call(("192.168.10.8", 0)) in udp.bind.call_args_list)
            self.assertIsNotNone(kwargs["private_relay"])
            args[5]["listings"] = 1
            return "duration"
        listen.side_effect = watch
        report = private_lobby.run("192.168.10.2/24", relay=True, players=2, expected_local="192.168.10.8")
        self.assertEqual((report["clients"], report["diagnostic"]["stage"]), (2, "listed"))
        self.assertFalse(report["compatibility_established"])

    def reference_report(self):
        report = {"listings": 1, "relay": {"headers": []}}
        rows = report["relay"]["headers"]
        for number, size in [(1, 16), (2, 38)] + [(3, 189), (5, 15)] * 6:
            data = bytes([number, 2]) + bytes(size - 2)
            direction = "to_console" if number in (2, 5) else "to_pc"
            rows.append(private_lobby.describe_header(data, direction, 0, data if len(rows) >= 4 else None))
        return report

    def test_compare_to_the_repeated_pair_and_report_first_change_only(self):
        report = self.reference_report()
        rows = report["relay"]["headers"]
        self.assertEqual(private_lobby.diagnostic(report), {"stage": "repeated_pair", "pairs": 6})
        rows[6]["same_as_previous"] = False
        self.assertEqual(private_lobby.diagnostic(report), {"stage": "changed_exchange", "first_difference": 7})
        rows[3]["size"] += 1
        self.assertEqual(private_lobby.diagnostic(report), {"stage": "changed_exchange", "first_difference": 4})
        self.assertEqual(private_lobby.diagnostic({"listings": 1, "session_observed": False}),
                         {"stage": "direct_unobserved"})
        self.assertEqual(private_lobby.diagnostic({"listings": 0}), {"stage": "no_listing"})
        self.assertEqual(private_lobby.diagnostic({"listings": 1, "relay": {"stop": "unexpected_first_reply"}}),
                         {"stage": "changed_exchange", "first_difference": 2})

    def test_partial_sequence_does_not_confirm_a_repeated_exchange(self):
        report = self.reference_report()
        rows = report["relay"]["headers"]
        del rows[7:]
        self.assertEqual(private_lobby.diagnostic(report), {"stage": "unanswered_request", "message": 7})
        report["relay"]["totals"] = {"to_pc": 4, "to_console": 4}
        self.assertEqual(private_lobby.diagnostic(report), {"stage": "prefix_only", "compared": 7})
        rows[4]["same_as_previous"] = False
        self.assertEqual(private_lobby.diagnostic(report), {"stage": "changed_exchange", "first_difference": 5})

    @patch("sys.stdout", new_callable=io.StringIO)
    @patch("sys.stderr", new_callable=io.StringIO)
    @patch.object(private_lobby, "verify_client", return_value=True)
    @patch.object(kino, "check_route", return_value=("192.168.10.2", 17476))
    @patch("socket.socket")
    @patch("select.select")
    @patch("time.monotonic")
    def test_from_search_to_interface_reply_with_pc_friend(self, clock, select, sock, route, verify, err, out):
        now = 0
        clock.side_effect = lambda: now
        address = ("192.168.10.8", 51002)
        host, console = (address[0], 3074), ("192.168.10.2", 3074)
        probe, lan, endpoint = MagicMock(), MagicMock(), MagicMock()
        sock.side_effect = [nullcontext(udp) for udp in (probe, lan, endpoint)]
        probe.getsockname.return_value = endpoint.getsockname.return_value = address
        prefix = discovery.FRAMED_GETINFO_PREFIX
        lan.recvfrom.return_value = (prefix + discovery.lan_checksum(prefix[2:]), route.return_value)
        lan.sendto.side_effect = lambda payload, _: len(payload)
        request = bytes([13, 2, 0]) + bytes(14)
        request += b"".join(socket.inet_aton(ip) + port.to_bytes(2, "little") for ip, port in (console, address))
        first = bytes([1, 2]) + bytes(14)
        reply = bytes([2, 2]) + bytes(36)
        endpoint.recvfrom.side_effect = [(request, console), (first, console), (reply, host), (request, console)]
        events = iter([lan, None, endpoint, endpoint, endpoint, endpoint, None])
        def wait(readers, _out, _err, timeout):
            nonlocal now
            ready = next(events)
            if ready is None:
                now += timeout
                return [], [], []
            self.assertIn(ready, readers)
            return [ready], [], []
        select.side_effect = wait
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "console.log"
            log.write_bytes(b"Received joinParty from PRIVATE\n")
            def on_send(data, peer):
                with log.open("ab") as stream:
                    if data[0] == 12:
                        stream.write(b"Received connectReq! Sending response...\n")
                    elif peer == host:
                        stream.write(b"Security ID is not registered. PRIVATE\n")
            endpoint.sendto.side_effect = on_send
            result = private_lobby.run("192.168.10.2/24", relay=True, players=2, headers=True,
                                       local_interface=True, expected_local=host[0], log=log)
        self.assertEqual(result["before_session"]["markers"], ["direct_received"])
        self.assertEqual(result["client_log"]["markers"], ["session_id_unregistered"])
        self.assertEqual(result["relay"]["late_address_checks"], 1)
        self.assertGreaterEqual(result["relay"]["peak_check_ms"], 0)
        self.assertNotIn("PRIVATE", str(result))
        self.assertEqual(out.getvalue(), "READY\n")
        payload, target = lan.sendto.call_args.args
        self.assertEqual(target, ("192.168.10.255", 17476))
        self.assertTrue(discovery.valid_lan_checksum(payload))
        self.assertEqual(discovery.describe(payload[:-2], framed=True)["clients"], 2)
        self.assertEqual(endpoint.sendto.call_args_list, [call(b"\x0c" + request[1:], console),
                                                          call(first, host), call(reply, console)])
        self.assertEqual(result["mode"], "interface_relay")
        self.assertEqual(result["diagnostic"]["stage"], "host_replied")
        self.assertFalse(result["compatibility_established"])
        self.assertNotIn("192.168.", str(result))

    @patch.object(private_lobby, "verify_client")
    @patch.object(private_lobby.select, "select")
    def test_interface_route_uses_one_port_and_only_two_exact_peers(self, select, verify):
        bound = ("192.168.10.8", 51002)
        host, console = (bound[0], 3074), ("192.168.10.2", 3074)
        sock = MagicMock()
        sock.getsockname.return_value = bound
        first = bytes([1, 2]) + bytes(14)
        reply = bytes([2, 2]) + bytes(36)
        trace = [(reply, ("192.168.10.3", 3074)), (reply, (host[0], 3075)),
                 (b"early", console), (reply, host), (b"unrelated", (console[0], 3000)),
                 (b"private", console), (b"reply", host)]
        sock.recvfrom.side_effect = trace
        select.side_effect = [([sock], [], [])] * len(trace) + [([], [], [])]
        with patch("socket.socket", side_effect=AssertionError("unexpected extra socket")):
            row = private_lobby.relay_session(sock, console, first, time.monotonic() + 10,
                                              headers=True, local_interface=True)
        self.assertEqual(sock.sendto.call_args_list, [call(first, host), call(reply, console),
                                                       call(b"private", host), call(b"reply", console)])
        self.assertEqual(row["pc_route"], "bound_interface")
        self.assertNotIn("transport", row)
        self.assertEqual(row["to_pc"], [16, 7])
        self.assertEqual(row["to_console"], [38, 5])
        self.assertNotIn("192.168.", str(row))
        self.assertNotIn("private", str(row))
        self.assertEqual(verify.call_count, 4)
        sock.close.assert_not_called()
        for unsafe in (("127.0.0.1", 50000), ("8.8.8.8", 50000), (console[0], 50000), host):
            sock.getsockname.return_value = unsafe
            with self.assertRaises(ValueError):
                private_lobby.relay_session(sock, console, first, time.monotonic() + 10, local_interface=True)
        self.assertEqual(sock.sendto.call_count, 4)

    @patch.object(private_lobby.select, "select")
    def test_transport_counts_receipts_separately_from_sends(self, select):
        host, console = ("192.168.10.8", 3074), ("192.168.10.2", 3074)
        endpoint = MagicMock()
        endpoint.getsockname.return_value = (host[0], 51002)
        first = b"\x01\x02" + bytes(14)
        reply = b"\x02\x02" + bytes(36)
        check = b"\x0d\x02\x00" + bytes(26)
        trace = [(reply, ("192.168.10.3", 3074)), (reply, (host[0], 3075)),
                 (first, console), (check, console), (first, console), (b"other", console),
                 (reply, host), (b"PRIVATE", console), (reply, host), (b"PRIVATE", console)]
        endpoint.recvfrom.side_effect = trace
        select.side_effect = [([endpoint], [], [])] * len(trace) + [([], [], [])]
        owner = MagicMock()
        row = private_lobby.relay_session(endpoint, console, first, time.monotonic() + 10,
                                          headers=True, local_interface=True, owner_check=owner)
        self.assertEqual(row["transport"], {
            "path": "lan", "console_received": 7, "host_received": 2, "host_other_port": 1,
            "lan_other_address": 1, "unexpected_client_port": 0,
            "initial_retries": 2, "other_before_reply": 1, "first_reply_rejected": 0,
            "console_duplicates": 2, "host_duplicates": 1,
        })
        self.assertEqual(row["late_address_checks"], 1)
        self.assertEqual(endpoint.sendto.call_args_list, [call(first, host)] + [
            call(reply, console), call(b"PRIVATE", host)] * 2)
        self.assertEqual(owner.call_count, 5)
        self.assertNotIn("PRIVATE", str(row))
        self.assertNotIn("192.168.", str(row))

    @patch.object(private_lobby.socket, "socket")
    @patch.object(private_lobby.select, "select")
    def test_loopback_reject_counts_and_time_remaining_after_console_retries(self, select, socket_factory):
        native = socket_factory.return_value.__enter__.return_value
        endpoint = MagicMock()
        endpoint.getsockname.return_value = ("192.168.10.8", 51002)
        console = ("192.168.10.2", 3074)
        first = b"\x01\x02" + bytes(14)
        native.recvfrom.return_value = b"PRIVATE", ("127.0.0.2", 3074)
        endpoint.recvfrom.side_effect = [
            (b"PRIVATE", ("192.168.10.3", 3074)),
            (first, (console[0], 53999)),
            *[(first, console)] * 5,
        ]
        now = 40.0
        # Absolute poll times. No requests are manufactured by the relay.
        polls = iter([(40.1, native), (40.2, endpoint), (40.3, endpoint),
                      *((t, endpoint) for t in range(41, 46)), (55, None)])

        def wait(readers, writers, errors, timeout):
            nonlocal now
            self.assertAlmostEqual(timeout, 55 - now)
            now, ready = next(polls)
            return ([] if ready is None else [ready]), [], []

        def verify():
            nonlocal now
            now += 0.04

        select.side_effect = wait
        with patch.object(private_lobby.time, "monotonic", side_effect=lambda: now):
            row = private_lobby.relay_session(endpoint, console, first, 90, headers=True,
                                              owner_check=verify, allow_retries=True)
        result = party_link.outcome(row)
        self.assertEqual(result["stage"], "no_host_reply_observed")
        for key in ("loopback_other_address", "lan_other_address", "unexpected_client_port"):
            self.assertEqual(result["transport"][key], 1)
        self.assertEqual(result["transport"]["console_received"], 6)
        self.assertEqual(result["transport"]["host_received"], 0)
        self.assertEqual(result["timing"], {
            "first_send_delay_ms": 40, "to_pc_ms": [0, 1000, 2000, 3000, 4000, 5000],
            "end_ms": 14960, "after_last_send_ms": 9960,
        })
        self.assertEqual(row["headers"][0]["ms"], 40)
        self.assertEqual(native.sendto.call_args_list, [call(first, ("127.0.0.1", 3074))] * 6)
        endpoint.sendto.assert_not_called()
        for private in ("192.168.", "127.0.", "53999", "PRIVATE"):
            self.assertNotIn(private, str(row))

    @patch.object(private_lobby.socket, "socket")
    @patch.object(private_lobby.select, "select")
    def test_last_poll_not_late_owner_check_ends_observation(self, select, socket_factory):
        endpoint = MagicMock()
        console = ("192.168.10.2", 3074)
        first = b"\x01\x02" + bytes(14)
        endpoint.recvfrom.return_value = first, console
        now = 0.0

        def wait(*_):
            nonlocal now
            now = 0.95
            return [endpoint], [], []

        def verify():
            nonlocal now
            now += 0.1

        select.side_effect = wait
        with patch.object(private_lobby.time, "monotonic", side_effect=lambda: now):
            row = private_lobby.relay_session(endpoint, console, first, 1, headers=True,
                                              owner_check=verify, allow_retries=True)
        self.assertEqual(row["stop"], "duration")
        self.assertEqual(row["timing"], {
            "first_send_delay_ms": 100, "to_pc_ms": [0], "end_ms": 850, "after_last_send_ms": 850,
        })
        socket_factory.return_value.__enter__.return_value.sendto.assert_called_once()

    @patch.object(private_lobby.socket, "socket")
    @patch.object(private_lobby.select, "select")
    def test_transport_distinguishes_silence_from_a_discarded_reply(self, select, socket_factory):
        endpoint = MagicMock()
        native = socket_factory.return_value.__enter__.return_value
        first = b"\x01\x02" + bytes(14)
        for reply, stop in ((None, "duration"), (b"PRIVATE", "unexpected_first_reply"),
                            (b"\x02\x02" + b"\xff" * 4 + bytes(32), "out_of_band")):
            with self.subTest(stop=stop):
                native.recvfrom.return_value = reply, ("127.0.0.1", 3074)
                select.side_effect = [([native] if reply else [], [], [])]
                row = private_lobby.relay_session(endpoint, ("192.168.10.2", 3074), first,
                                                  time.monotonic() + 10, owner_check=MagicMock())
                counters = row["transport"]
                self.assertEqual(row["stop"], stop)
                self.assertEqual(counters["path"], "loopback")
                self.assertEqual(counters["host_other_port"], 0)
                self.assertEqual(counters["host_received"], int(reply is not None))
                self.assertEqual(counters["first_reply_rejected"], int(reply is not None))
                self.assertNotIn("PRIVATE", str(row))
                endpoint.sendto.assert_not_called()

    @patch.object(private_lobby, "verify_client")
    def test_interface_relay_local_udp_round_trip(self, verify):
        # Replace addresses only at the boundary. All kernel traffic stays on
        # ephemeral loopback ports. No BO1 sockets, LAN or captured data.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as gateway, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as console:
            for sock in (gateway, game, console):
                sock.bind(("127.0.0.1", 0))
                sock.settimeout(1)
            host = ("192.168.10.8", 3074)
            source = ("192.168.10.2", 3074)
            peers = {host: game, source: console}
            mapped = {sock.getsockname(): peer for peer, sock in peers.items()}
            first = bytes([1, 2]) + bytes(14)
            reply = bytes([2, 2]) + bytes(36)
            forwarded = []
            def transmit(packet, target):
                gateway.sendto(packet, peers[target].getsockname())
                data, peer = peers[target].recvfrom(1500)
                self.assertEqual(peer, gateway.getsockname())
                forwarded.append(data)
                if len(forwarded) < 4:
                    peers[target].sendto([reply, b"next", b"answer"][len(forwarded) - 1], peer)
            def receive(size):
                data, peer = gateway.recvfrom(size)
                return data, mapped[peer]
            endpoint = MagicMock()
            endpoint.getsockname.return_value = (host[0], gateway.getsockname()[1])
            endpoint.fileno.side_effect = gateway.fileno
            endpoint.sendto.side_effect = transmit
            endpoint.recvfrom.side_effect = receive
            report = private_lobby.relay_session(endpoint, source, first, time.monotonic() + 0.5,
                                                 headers=True, local_interface=True)
            self.assertEqual(forwarded, [first, reply, b"next", b"answer"])
            self.assertEqual(report["stop"], "duration")
            self.assertEqual(report["to_console"], [38, 6])

    @patch.object(private_lobby, "verify_client")
    @patch.object(private_lobby.time, "monotonic", return_value=0)
    @patch.object(private_lobby.socket, "socket")
    @patch.object(private_lobby.select, "select")
    def test_exact_peers_unchanged_messages_and_limits(self, select, sock, clock, verify):
        native = sock.return_value.__enter__.return_value
        endpoint = MagicMock()
        peer = ("192.168.10.2", 3074)
        first = b"\x01\x02" + bytes(14)
        reply = bytes([2, 2]) + b"x" * 36
        native.recv.return_value = reply
        select.side_effect = [([native], [], []), ([endpoint], [], []), ([endpoint], [], [])] + [
            ([native], [], [])] * 12
        endpoint.recvfrom.side_effect = [(b"wrong", ("192.168.10.3", 3074)), (b"next", peer)]
        row = private_lobby.relay_session(endpoint, peer, first, 40)
        native.connect.assert_called_once_with(("127.0.0.1", 3074))
        self.assertEqual(native.send.call_args_list, [call(first), call(b"next")])
        self.assertEqual(endpoint.sendto.call_args_list, [call(reply, peer)] * 12)
        self.assertEqual(row, {"to_pc": [16, 4], "to_console": [38] * 12, "stop": "limit"})
        self.assertEqual(select.call_args.args[-1], 15)
        self.assertEqual(verify.call_count, 14)

    @patch.object(private_lobby, "verify_client")
    @patch.object(private_lobby.time, "monotonic", return_value=0)
    @patch.object(private_lobby.socket, "socket")
    @patch.object(private_lobby.select, "select")
    def test_unexpected_or_late_reply_is_not_sent(self, select, sock, clock, verify):
        native = sock.return_value.__enter__.return_value
        endpoint = MagicMock()
        args = (endpoint, ("192.168.10.2", 3074), b"\x01\x02" + bytes(14), 3)
        select.return_value = ([native], [], [])
        for reply in (b"x" * 38, bytes([2, 2]) + b"x" * 37, b"PRIVATE-REPLY!",
                      discovery.OOB + b"disconnect"):
            native.recv.return_value = reply
            relay = private_lobby.relay_session(*args)
            self.assertEqual(relay["stop"], "unexpected_first_reply")
            self.assertNotIn("PRIVATE", str(relay))
            stage = private_lobby.diagnostic({"listings": 1, "relay": relay})["stage"]
            self.assertEqual(stage, "host_disconnect" if reply == discovery.OOB + b"disconnect"
                             else "changed_exchange")
        clock.side_effect = [0, 0, 0, 3]
        native.recv.return_value = bytes([2, 2]) + b"x" * 36
        self.assertEqual(private_lobby.relay_session(*args)["stop"], "duration")
        endpoint.sendto.assert_not_called()

    def test_listing_identifies_the_probe_only(self):
        data = private_lobby.listing(("192.168.10.8", 51002))
        self.assertTrue(discovery.valid_lan_checksum(data))
        fields = discovery.fields(data[:-2], framed=True)
        self.assertEqual(set(fields), {*discovery.SHARED, b"hostaddr", b"challenge", b"protocol"})
        self.assertEqual(fields[b"hostname"], b"T5ZR-private")
        self.assertEqual(discovery.seats(fields), (1, 4))
        self.assertEqual(fields[b"protocol"], b"3145")

    @patch("sys.stdout", new_callable=io.StringIO)
    @patch.object(route_preview, "diagnostic_window", return_value={})
    @patch.object(kino, "check_route")
    def test_live_requires_repeated_confirmation_and_local_destination(self, route, window, output):
        with patch("sys.stdin", io.StringIO("CLIENT_T5_OK\n")):
            report = private_lobby.run("192.168.10.2/24")
            args = window.call_args.args
            self.assertEqual(args[4:9], (True, 3074, private_lobby.verify_client, "127.0.0.1", 1))
            self.assertEqual(report["source"], "operator_confirmed")
            with self.assertRaises(ValueError):
                args[6]()
        self.assertEqual(output.getvalue(), "CHECK\nCHECK\n")

    @patch("sys.stdout", new_callable=io.StringIO)
    @patch.object(kino, "check_route")
    def test_no_client_or_invalid_network_prevents_probe(self, route, output):
        for address in ("127.0.0.1/24", "192.168.10.2/23", "192.168.10.2/24"):
            with patch("sys.stdin", io.StringIO("wrong client\n")), self.assertRaises(ValueError):
                private_lobby.run(address)
        route.assert_not_called()
        self.assertEqual(output.getvalue(), "CHECK\n")


class ExtendedTrialTests(unittest.TestCase):
    host = ("192.168.10.8", 3074)
    console = ("192.168.10.2", 3074)
    reply = (0.25, host, b"\x02\x02" + bytes(36))

    def simulate(self, events, *, extended=True):
        # A selection at t=128 s leaves just one second in the discovery window.
        now = 128
        endpoint = MagicMock()
        endpoint.getsockname.return_value = (self.host[0], 51002)
        arrivals = iter(events)

        def wait(readers, _out, _err, timeout):
            nonlocal now
            self.assertEqual(readers, [endpoint])
            event = next(arrivals, None)
            if event is None or 128 + event[0] > now + timeout:
                now += timeout
                return [], [], []
            now = 128 + event[0]
            endpoint.recvfrom.return_value = (event[2], event[1])
            return readers, [], []

        def window(*args, private_relay, **kwargs):
            relay = private_relay(endpoint, self.console, b"\x01\x02" + bytes(14), 129)
            return {"listings": 1, "relay": relay}

        with patch("socket.socket", side_effect=AssertionError("network")), \
                patch("time.monotonic", side_effect=lambda: now), patch("select.select", side_effect=wait), \
                patch.object(private_lobby, "verify_client"), patch.object(kino, "check_route"), \
                patch.object(route_preview, "diagnostic_window", side_effect=window):
            report = private_lobby.run(self.console[0] + "/24", relay=True, headers=True,
                                       local_interface=True, expected_local=self.host[0], extended_trial=extended)
        self.assertEqual(report["mode"], "extended_trial" if extended else "interface_relay")
        self.assertFalse(report["compatibility_established"])
        self.assertNotIn("PRIVATE", str(report))
        row = report["relay"]
        counts = row.get("totals") or {key: len(row[key]) for key in ("to_pc", "to_console")}
        self.assertEqual(endpoint.sendto.call_count, sum(counts.values()))
        return row, now - 128

    def test_late_selection_and_bounded_statistics_for_five_minutes(self):
        events = [(t, peer, b"PRIVATE") for t in range(10, 301, 10) for peer in (self.console, self.host)]
        row, elapsed = self.simulate([self.reply, *events])
        self.assertEqual((row["stop"], elapsed), ("duration", 300))
        self.assertEqual(row["totals"], {"to_pc": 30, "to_console": 30})
        self.assertEqual((len(row["to_pc"]), len(row["to_console"])), (12, 11))
        self.assertEqual(len(row["headers"]), 23)

    def test_each_direction_must_stay_active(self):
        for peer, deadline in ((self.host, 15), (self.console, 15.25)):
            with self.subTest(peer=peer):
                row, elapsed = self.simulate([self.reply, (5, peer, b"x"), (14, peer, b"x"),
                                              (14.5, ("192.168.10.4", 3074), b"x")])
                self.assertEqual((row["stop"], elapsed), ("duration", deadline))
                self.assertEqual(sum(row["totals"].values()), 4)

    def test_reference_sequence_ignores_late_checks_and_times_local_verification(self):
        events = [self.reply]
        for i in range(6):
            events += [(i + 0.3, self.console, bytes([3, 2]) + bytes(187)),
                       (i + 0.4, self.console, bytes([13, 2, 0]) + bytes(26)),
                       (i + 0.5, self.host, bytes([5, 2]) + bytes(13))]
        # A late address probe is neither session progress nor a timeout extension.
        with patch.object(private_lobby.time, "perf_counter", side_effect=[0, 0.070] * 14):
            row, elapsed = self.simulate(events, extended=False)
        self.assertEqual(elapsed, 1)
        self.assertEqual(row["late_address_checks"], 1)
        self.assertEqual(row["peak_check_ms"], 70)
        row, elapsed = self.simulate(events)
        self.assertEqual(row["late_address_checks"], 6)
        self.assertEqual(row["totals"], {"to_pc": 7, "to_console": 7})
        self.assertAlmostEqual(elapsed, 20.3)
        self.assertEqual(private_lobby.diagnostic({"listings": 1, "relay": row}),
                         {"stage": "repeated_pair", "pairs": 6})

    def test_no_extension_for_late_first_reply_or_short_mode(self):
        row, elapsed = self.simulate([(1, self.host, self.reply[2])])
        self.assertEqual((elapsed, row["totals"]["to_console"]), (1, 0))
        row, elapsed = self.simulate([self.reply, (2, self.console, b"x")], extended=False)
        self.assertEqual((elapsed, row["to_pc"], row["to_console"]), (1, [16], [38]))
        self.assertNotIn("totals", row)

    def test_rate_limit_counts_both_directions_and_resets_each_second(self):
        events = [(0.5, self.console, b"x")] * 248 + [(1, self.host, b"y")] * 251
        row, elapsed = self.simulate([self.reply, *events])
        self.assertEqual((row["stop"], elapsed), ("rate_limit", 1))
        self.assertEqual(row["totals"], {"to_pc": 249, "to_console": 251})

    def test_out_of_band_commands_never_forwarded(self):
        with self.assertRaises(ValueError):
            private_lobby.relay_session(None, self.console, b"\x01\x02" + b"\xff" * 4 + bytes(10), 1)
        for peer in (self.host, self.console):
            for prefix in (b"", b"\x00\x04"):
                with self.subTest(peer=peer, prefix=prefix):
                    row, _ = self.simulate([self.reply, (0.5, peer, prefix + discovery.T5_QUERY)])
                    self.assertEqual(row["stop"], "out_of_band")
                    self.assertEqual(row["totals"], {"to_pc": 1, "to_console": 1})

    def test_requires_full_interface_mode_before_io(self):
        options = dict(relay=True, headers=True, local_interface=True, expected_local=self.host[0])
        with patch.object(private_lobby, "verify_client", side_effect=AssertionError("unexpected check")):
            for missing in options:
                bad = options.copy()
                del bad[missing]
                with self.subTest(missing=missing), self.assertRaises(ValueError):
                    private_lobby.run(self.console[0] + "/24", extended_trial=True, **bad)
