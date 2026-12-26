"""In-memory checks for the public listing preview. No network or game needed."""

import contextlib
import base64
import io
import json
import socket
import unittest
from unittest.mock import MagicMock, call, patch

from tools.lan_bridge import compat, discovery, kino, lobby, route_preview


DEVICE = compat.lan_interface("192.168.10.2/24")
PEER = (str(DEVICE.ip), 17476)
SEARCH = discovery.FRAMED_GETINFO_PREFIX + b"??"
HOST = discovery.INFO_RESPONSE + b"\\".join(
    part for pair in {**kino.PUBLIC_KINO, b"clients": b"1"}.items() for part in pair)
EMPTY = HOST.replace(b"clients\\1", b"clients\\0")
PUBLIC = kino.public_listing(HOST, 3141)


class RoutePreviewTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        enter = stack.enter_context
        self.stderr = enter(contextlib.redirect_stderr(io.StringIO()))
        self.stdout = enter(contextlib.redirect_stdout(io.StringIO()))
        self.sock = enter(patch("socket.socket"))
        self.lan = self.sock.return_value.__enter__.return_value
        self.route = enter(patch.object(kino, "check_route", return_value=PEER))
        self.fetch = enter(patch.object(kino, "fetch", return_value=HOST))
        self.protocol = enter(patch.object(kino, "log_protocol", return_value=3141))
        self.log = MagicMock()
        self.now = 0
        self.events = []
        self.sends = []
        enter(patch.object(route_preview.time, "monotonic", side_effect=lambda: self.now))
        self.lan.recvfrom.side_effect = self.receive
        self.lan.sendto.side_effect = self.send

    def receive(self, size):
        timeout = self.lan.settimeout.call_args.args[0]
        self.assertGreater(timeout, 0)
        if not self.events or self.events[0][0] > self.now + timeout:
            self.now += timeout
            raise socket.timeout()
        at, data, source = self.events.pop(0)
        self.now = max(at, self.now)
        return data, source

    def send(self, listing, destination):
        self.sends.append(self.now)
        return len(listing)

    def test_direct_filters_peers_and_stays_open_for_fifteen_seconds(self):
        self.events = [(1, SEARCH, ("192.168.10.9", 17476)), (2, SEARCH, (PEER[0], 17477)),
                       (3, b"PRIVATE", PEER), (4, lobby.REQUEST, PEER),
                       (44, SEARCH, PEER), (44.1, SEARCH, PEER), (45, SEARCH, PEER),
                       (46.5, SEARCH, PEER), (49, SEARCH, PEER), (59, SEARCH, PEER)]
        row = route_preview.preview(DEVICE, self.log)
        self.assertEqual(self.now, 59)
        self.assertEqual(row["stop"], "duration")
        self.assertEqual(row["first_search_ms"], 44000)
        self.assertEqual((row["searches"], row["listings"], row["limited_searches"]), (5, 3, 2))
        self.assertEqual((row["same_ip_other_port"], row["other_client_messages"],
                          row["request_during_preview"]), (1, 1, 1))
        self.assertEqual(row["reply_ms"], [0, 0, 0])
        self.assertEqual(self.sends, [44, 45, 46.5])
        self.assertEqual(self.fetch.call_count, 4)
        self.protocol.assert_called_once_with(self.log)
        self.route.assert_called_once_with(DEVICE)
        self.sock.assert_called_once_with(socket.AF_INET, socket.SOCK_DGRAM)
        self.lan.bind.assert_called_once_with(("0.0.0.0", 17476))
        self.assertNotIn(call(socket.SOL_SOCKET, socket.SO_BROADCAST, 1), self.lan.setsockopt.call_args_list)
        self.assertEqual(self.lan.sendto.call_args_list, [call(PUBLIC, PEER)] * 3)
        for marker in ("PRIVATE", "192.168.", "T5ZR-local-test", "xxx"):
            self.assertNotIn(marker, json.dumps(row) + self.stderr.getvalue())

    def test_explicit_directed_broadcast_groups_duplicates_without_extending_wait(self):
        self.events = [(0, SEARCH, PEER), (0.03, SEARCH, PEER), (0.09, SEARCH, PEER),
                       (1.05, SEARCH, PEER), (2, SEARCH, PEER), (14.95, SEARCH, PEER)]
        row = route_preview.preview(compat.lan_interface("192.168.10.2/30"), self.log,
                                    broadcast=True, delay_ms=100)
        self.assertEqual(self.now, 15)
        self.assertEqual(row["route"], "directed_broadcast")
        self.assertEqual(row["reply_ms"], [100, 100])
        self.assertEqual(row["last_search_to_send_ms"], [10, 100])
        self.assertEqual(row["coalesced_searches"], 2)
        self.assertEqual(row["limited_searches"], 2)  # one too soon and one too late
        self.assertEqual(row["searches"], row["coalesced_searches"] + row["limited_searches"] + row["listings"])
        self.assertEqual(self.sends, [0.1, 2.1])
        self.lan.setsockopt.assert_any_call(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.assertEqual(self.lan.sendto.call_args_list, [call(PUBLIC, ("192.168.10.3", 17476))] * 2)
        self.assertNotIn(b"??", PUBLIC)

    def test_no_search_never_triggers_a_send_or_extends_the_deadline(self):
        self.events = [(0, SEARCH[:-1], PEER), (44, lobby.REQUEST, PEER), (45, SEARCH, PEER)]
        row = route_preview.preview(DEVICE, self.log, broadcast=True)
        self.assertEqual((row["stop"], row["searches"], self.now), ("no_query", 0, 45))
        self.assertIsNone(row["first_search_ms"])
        self.lan.sendto.assert_not_called()
        self.fetch.assert_called_once_with()

    def test_console_discovery_changes_only_the_public_version_and_never_joins(self):
        self.events = [(1, SEARCH, PEER), (2, lobby.REQUEST, PEER)]
        row = route_preview.preview(DEVICE, self.log, broadcast=True, console_discovery=True)
        self.assertEqual((row["server_protocol"], row["discovery_protocol"]), (3141, 3145))
        self.assertEqual(row["request_during_preview"], 1)
        self.lan.sendto.assert_called_once_with(PUBLIC.replace(b"3141", b"3145"), ("192.168.10.255", 17476))
        self.assertNotIn(self.lan.sendto.call_args.args[0], kino.listing_variants(HOST, 3141).values())
        self.protocol.return_value = 3145
        with self.assertRaises(ValueError):
            route_preview.preview(DEVICE, self.log, broadcast=True, console_discovery=True)
        self.assertEqual(self.fetch.call_count, 2)

    def test_checked_broadcast_verifies_search_and_handles_odd_size(self):
        prefix = discovery.FRAMED_GETINFO_PREFIX
        query = prefix + discovery.internet_checksum(prefix[2:])
        self.events = [(1, SEARCH, PEER), (2, query, PEER)]
        row = route_preview.preview(DEVICE, self.log, broadcast=True, console_discovery=True, checksum=True)
        body = PUBLIC.replace(b"3141", b"3145")
        tail = discovery.internet_checksum(body[2:-1] + b"\0" + body[-1:])
        self.assertEqual((row["invalid_search_checksum"], row["bytes"]), (1, 137))
        self.lan.sendto.assert_called_once_with(body + tail, ("192.168.10.255", 17476))

    def test_native_session_probe_only_relays_one_identical_init_on_loopback(self):
        packet = bytes([1, 2]) + b"x" * 14
        for data, port in [(packet, 80), (packet[:-1], 3074), (bytes(16), 3075)]:
            with self.assertRaises(ValueError):
                route_preview.session_check(data, port)
        self.sock.assert_not_called()
        self.lan.recv.return_value = b"private"
        self.assertEqual(route_preview.session_check(packet, 3075), {"result": "reply", "size": 7})
        self.lan.connect.assert_called_once_with(("127.0.0.1", 3075))
        self.lan.send.assert_called_once_with(packet)
        self.lan.recv.side_effect = socket.timeout()
        self.assertEqual(route_preview.session_check(packet, 3075), {"result": "timeout"})

    def test_require_the_dedicated_servers_actual_dw_port(self):
        bound = b"Bound DW port to 3075\r\n"
        self.log.open.return_value = io.BytesIO(bound * 2)
        route_preview.verify_session_port(self.log, 3075)
        for data in (b"", b"Binding to 3075", bound + b"Bound DW port to 3074\n"):
            self.log.open.return_value = io.BytesIO(data)
            with self.assertRaises(ValueError):
                route_preview.verify_session_port(self.log, 3075)

    def test_address_is_local_and_no_console_identity_is_present(self):
        test = ("192.168.10.8", 51002)
        addr = socket.inet_aton(test[0]) + test[1].to_bytes(2, "little")
        payload = route_preview.endpoint_listing(HOST, 3141, test)
        self.assertEqual(len(payload), 199)
        self.assertTrue(discovery.valid_lan_checksum(payload))
        value = base64.b64decode(payload[:-2].split(b"\\hostaddr\\")[1], validate=True)
        self.assertEqual(value, addr + b"\x00\xff\x00\xff\x00\x00" * 4 + addr + b"\x01")
        self.assertEqual(discovery.describe(payload[:-2], framed=True)["session"]["missing"],
                         ["secid", "seckey"])
        for endpoint in (("127.0.0.1", 3074), ("8.8.8.8", 3074), (test[0], 1023)):
            with self.assertRaises(ValueError):
                route_preview.endpoint_listing(HOST, 3141, endpoint)

    def test_only_confirm_the_two_real_addresses(self):
        source = (PEER[0], 3074)
        local = ("192.168.10.8", 51002)
        data = bytes([13, 2, 0]) + bytes(14)
        data += b"".join(socket.inet_aton(ip) + port.to_bytes(2, "little") for ip, port in (source, local))
        ack = route_preview.address_reply(data, source, local, PEER[0])
        self.assertEqual(ack, b"\x0c" + data[1:])
        for packet in (data[:-1], data + b"A", ack, data[:17] + bytes(12)):
            self.assertIsNone(route_preview.address_reply(packet, source, local, PEER[0]))
        for client, host in ((PEER, local), (source, (local[0], 51003)), (("192.168.10.7", 3074), local)):
            self.assertIsNone(route_preview.address_reply(data, client, host, PEER[0]))

    def test_only_one_fresh_request_after_ack_can_reach_an_empty_server(self):
        self.check_init_after_ack()

    def test_noise_after_ack_does_not_consume_the_single_dedicated_probe(self):
        self.check_init_after_ack(noise=True)

    def test_noise_after_ack_does_not_consume_or_extend_the_private_probe(self):
        self.check_init_after_ack(noise=True, private=True)

    def check_init_after_ack(self, *, noise=False, private=False):
        source = (PEER[0], 3074)
        local = ("192.168.10.8", 51002)
        req = bytes([13, 2, 0]) + bytes(14)
        req += b"".join(socket.inet_aton(ip) + port.to_bytes(2, "little") for ip, port in (source, local))
        init = bytes([1, 2]) + b"PRIVATE" * 2
        prefix = discovery.FRAMED_GETINFO_PREFIX
        self.events = [(0.01, prefix + discovery.lan_checksum(prefix[2:]), PEER)]
        endpoint = MagicMock()
        endpoint.getsockname.return_value = local
        packets = [(init, source), (req, source), (req, source)]
        if noise:
            packets += [(init, ("192.168.10.3", 3074)), (init, (source[0], 3076)),
                        (b"other", source), (init[:-1], source), (b"\x01\x02" + b"\xff" * 4 + bytes(10), source)]
        packets += [(init, source), (init, source)]
        endpoint.recvfrom.side_effect = packets
        self.fetch.return_value = EMPTY
        def wait(sockets, _out, _err, timeout):
            if self.events:
                return [self.lan], [], []
            if endpoint.recvfrom.call_count < len(packets) and self.sends:
                return [endpoint], [], []
            self.now += timeout
            return [], [], []
        listing = route_preview.endpoint_listing(EMPTY, 3141, local)
        relay = MagicMock(return_value={}) if private else None
        row = dict(route_preview._counters(listing, 100, True), endpoint_packets=0,
                   address_requests=0, address_replies=0, address_mismatch=0, after_reply=0)
        with patch.object(route_preview.select, "select", side_effect=wait), \
                patch.object(route_preview, "session_check", return_value={"result": "timeout"}) as forward:
            result = route_preview._listen(self.lan, PEER, ("192.168.10.255", 17476), EMPTY, listing,
                                           row, endpoint=endpoint, acknowledge=True, session_port=3074 if private else 3075,
                                           private_relay=relay, window=40)
        endpoint.sendto.assert_called_once_with(b"\x0c" + req[1:], source)
        if private:
            self.assertEqual(result, "private_relay_finished")
            relay.assert_called_once_with(endpoint, source, init, 40.01)
            forward.assert_not_called()
        else:
            self.assertEqual(result, "duration")
            self.assertEqual(self.now, 40.01)
            forward.assert_called_once_with(init, 3075)
        self.assertEqual(row["after_reply"], (3 if noise else 0) + (1 if private else 2))
        self.assertEqual(row.get("ignored_before_association", 0), 3 if noise else 0)
        self.assertEqual(row["address_replies"], 1)
        self.assertEqual(row["next_size"], 5 if noise else 16)
        self.assertTrue(row["association_request"])
        self.assertNotIn("PRIVATE", json.dumps(row))

    def test_active_round_requires_confirmed_player_and_recheck(self):
        self.check_confirmed_state(active_round=True)
        self.assertIn("peut bouger", self.stdout.getvalue())

    def test_waiting_player_requires_confirmed_player_and_recheck(self):
        self.check_confirmed_state(waiting_player=True)
        self.assertIn("en attente", self.stdout.getvalue())

    def test_mixed_session_states_rejected_before_io(self):
        for kwargs in (dict(waiting_player=True), dict(active_round=True, waiting_player=True, session_port=3075)):
            with self.assertRaises(ValueError):
                route_preview.endpoint_control(DEVICE, self.log, acknowledge=True, **kwargs)
        self.fetch.assert_not_called()

    def check_confirmed_state(self, **state):
        for answer, final in (("n", HOST), ("o", EMPTY), ("o", HOST)):
            self.fetch.side_effect = [EMPTY, final]
            with patch.object(route_preview, "verify_session_port"), \
                    patch.object(kino, "wait_for_player", return_value=HOST) as wait, \
                    patch("builtins.input", return_value=answer), \
                    patch.object(route_preview, "endpoint_window", return_value={}) as window:
                report = route_preview.endpoint_control(DEVICE, self.log, acknowledge=True,
                                                        session_port=3075, **state)
            wait.assert_called_once_with(EMPTY)
            self.assertEqual(window.called, answer == "o" and final == HOST)
            if window.called:
                window.assert_called_once_with(DEVICE, PEER, 3141, HOST, True, 3075)
                self.assertEqual(report["pc_state_at_confirmation"], "active" if state.get("active_round") else "waiting")

    def test_invalid_options_rejected_before_io(self):
        for device, kw in [(DEVICE, {"delay_ms": d}) for d in (-1, 0.0, False, 50, 101)] + [
                (DEVICE, {"broadcast": 1}), ("192.168.10.2/23", {"broadcast": True}),
                ("127.0.0.2/24", {}), ("192.168.10.2/31", {}), ("8.8.8.8/24", {})]:
            with self.subTest(device=device, kw=kw), self.assertRaises(ValueError):
                route_preview.preview(device, self.log, **kw)
        self.sock.assert_not_called()
        self.protocol.assert_not_called()
        self.route.assert_not_called()
        self.fetch.assert_not_called()

    def test_unexpected_protocol_or_host_prevents_binding(self):
        self.protocol.return_value = 3145
        with self.assertRaises(ValueError):
            route_preview.preview(DEVICE, self.log)
        self.fetch.assert_not_called()
        self.protocol.return_value = 3141
        for bad in (EMPTY, HOST + b"\\secid\\PRIVATE", HOST.replace(b"T5ZR", b"other")):
            self.fetch.return_value = bad
            with self.assertRaises(ValueError):
                route_preview.preview(DEVICE, self.log)
        self.sock.assert_not_called()

    def test_changed_host_or_failed_fetch_never_sends_cached_listing(self):
        for reply, reason in [(EMPTY, "host_changed"), (socket.timeout(), "upstream_timeout"),
                              (OSError("PRIVATE"), "network_error")]:
            self.events = [(self.now, SEARCH, PEER)]
            self.fetch.side_effect = [HOST, reply]
            row = route_preview.preview(DEVICE, self.log)
            self.assertEqual(row["stop"], reason)
            self.assertNotIn("PRIVATE", json.dumps(row))
        self.lan.sendto.assert_not_called()

    def test_late_upstream_response_is_discarded(self):
        def delayed_fetch():
            if self.fetch.call_count > 1:
                self.now += 2
            return HOST

        self.fetch.side_effect = delayed_fetch
        self.events = [(0, SEARCH, PEER)]
        self.assertEqual(route_preview.preview(DEVICE, self.log)["stop"], "expired_query")
        self.lan.sendto.assert_not_called()

    def test_foreign_packet_budget_is_bounded(self):
        self.events = [(0, SEARCH, ("192.168.10.9", 17476))] * 1000
        self.assertEqual(route_preview.preview(DEVICE, self.log)["stop"], "packet_limit")
        self.lan.sendto.assert_not_called()


if __name__ == "__main__":
    unittest.main()
