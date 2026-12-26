"""Synthetic Linux ancillary data and datagrams. Never open a live socket."""

import contextlib
import io
import ipaddress
import json
import socket
import unittest
from unittest.mock import MagicMock, patch

from tools.lan_bridge import discovery, native_route as route


DEVICE = ipaddress.IPv4Interface("192.168.10.50/27")
LOCAL = "192.168.10.40"
PEER = (str(DEVICE.ip), 17476)
DIRECTED = "192.168.10.63"
LIMITED = "255.255.255.255"
SEARCH = discovery.FRAMED_GETINFO_PREFIX + discovery.lan_checksum(discovery.PARTY_QUERY)
LISTING = (discovery.FRAMED_INFO_RESPONSE + b"challenge\\xxx\\protocol\\3145\\hostname\\PRIVATE_NAME"
           b"\\mapname\\zombie_theater\\clients\\1\\com_maxClients\\4\\gametype\\zom"
           b"\\PRIVATE_UNKNOWN\\PRIVATE_VALUE\\hw\\10\\secid\\PRIVATE_ID\\seckey\\PRIVATE_KEY"
           b"\\hostaddr\\PRIVATE_ADDRESS")


def pktinfo(target):
    # Linux in_pktinfo contains an interface index, a local IP and the IP destination.
    value = b"\x03\0\0\0" + socket.inet_aton(LOCAL) + socket.inet_aton(target)
    return socket.IPPROTO_IP, route.PKTINFO, value


def packet(data=SEARCH, target=DIRECTED, *, peer=PEER, flags=0):
    return data, [pktinfo(target)], flags, peer


class NativeRouteTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        enter = stack.enter_context
        self.output = enter(contextlib.redirect_stdout(io.StringIO()))
        self.answer = enter(patch("builtins.input", return_value="o"))
        self.socket = enter(patch("socket.socket", side_effect=AssertionError("network")))
        # Windows does not provide recvmsg or CMSG_SPACE.
        enter(patch.object(socket, "CMSG_SPACE", create=True, return_value=64))
        self.now = 0
        enter(patch.object(route.time, "monotonic", side_effect=lambda: self.now))
        enter(patch.object(route.select, "select", side_effect=self.ready))
        self.queue = []
        self.responses = []
        self.sock = MagicMock()
        self.sock.recvmsg.side_effect = lambda *args: self.queue.pop(0)
        self.sock.recv.side_effect = lambda size: self.queue.pop(0)[0][:size]
        self.sock.sendto.side_effect = self.send

    def ready(self, readers, writers, errors, timeout):
        self.assertEqual(readers, [self.sock])
        if self.queue:
            return readers, [], []
        self.now += timeout
        return [], [], []

    def send(self, data, destination):
        self.assertFalse(self.queue, "pre-existing packets must be discarded")
        self.queue.extend(self.responses)
        return len(data)

    def measure(self):
        return route.measure(self.sock, PEER, LOCAL, DEVICE.network)

    def test_internet_checksum_even_odd_and_envelope(self):
        data = bytes.fromhex("0001f203f4f5f6f7")
        self.assertEqual(discovery.internet_checksum(data).hex(), "220d")
        self.assertEqual(discovery.internet_checksum(data[:-1]).hex(), "2304")
        for prefix in (discovery.FRAMED_GETINFO_PREFIX, LISTING):
            wire = prefix + discovery.lan_checksum(prefix[2:])
            self.assertTrue(discovery.valid_lan_checksum(wire))
            self.assertFalse(discovery.valid_lan_checksum(wire[:-1]))
            self.assertFalse(discovery.valid_lan_checksum(wire[:-1] + bytes([wire[-1] ^ 1])))
        row = route.layout(wire)
        self.assertTrue(row["reply_checksum"])
        self.assertNotIn("PRIVATE", json.dumps(row))

    def test_destination_uses_ip_header_instead_of_local_interface(self):
        for target, expected in ((LOCAL, "unicast"), (DIRECTED, "directed_broadcast"),
                                 (LIMITED, "limited_broadcast"), (PEER[0], "unknown")):
            self.assertEqual(route.destination([pktinfo(target)], LOCAL, DEVICE.network), expected)
        level, kind, value = pktinfo(LOCAL)
        invalid = [(level + 1, kind, value), (level, kind + 1, value), (level, kind, value[:-1])]
        self.assertEqual(route.destination(invalid, LOCAL, DEVICE.network), "unknown")
        self.assertEqual(route.destination([], LOCAL, DEVICE.network), "unknown")

    def test_compare_to_translator_without_private_fields(self):
        body = (LISTING.split(b"\\PRIVATE_UNKNOWN")[0] + b"\\hw\\10\\seckey\\" + b"b" * 32 +
                b"\\secid\\" + b"a" * 16 + b"\\hostaddr\\" + b"A" * 50 + b"==")

        def shape(data):
            return route.layout(data + discovery.lan_checksum(data[2:]))["comparison"]

        self.assertEqual(shape(body), {"bridge_order": True, "reference_format_matches": True,
                                       "invitation_width_matches": True, "route_format_matches": True,
                                       "fixed_size": 251})
        self.assertEqual(shape(body), shape(body.replace(b"PRIVATE_NAME", b"A").replace(b"10", b"1")))
        self.assertFalse(shape(body[:-1])["route_format_matches"])
        self.assertFalse(shape(body.replace(b"a" * 16, b"x" * 16))["reference_format_matches"])
        self.assertIsNone(route.listing_shape(body + b"\x00\x00"))

    def test_two_identically_corrupted_searches_never_trigger_a_broadcast(self):
        damaged = SEARCH[:-1] + bytes([SEARCH[-1] ^ 1])
        self.queue = [packet(damaged), packet(damaged)]
        self.assertEqual(self.measure()["result"], "unexpected_search")
        self.answer.assert_not_called()
        self.sock.sendto.assert_not_called()

    def test_layout_exposes_categories_and_public_keys_only(self):
        for suffix, category in ((b"", "printable"), (b"\r\n", "crlf"), (b"\n", "lf"),
                                 (b"\x00", "nul"), (b"\x01", "nonprintable")):
            row = route.layout(LISTING + suffix)
            self.assertEqual(row["size"], len(LISTING + suffix))
            self.assertEqual(row["ending"], category)
            self.assertEqual(row["protocol"], 3145)
            self.assertTrue(row["hw_present"])
            self.assertEqual(row["session"], "present_unverified")
            self.assertEqual(row["order"], ["challenge", "protocol", "hostname", "mapname",
                                           "clients", "com_maxClients", "gametype", "other",
                                           "hw", "secid", "seckey", "hostaddr"])
            self.assertNotIn("PRIVATE", json.dumps(row))
        for malformed in (LISTING[2:], LISTING.replace(b"clients\\1", b"clients\\2"),
                          LISTING.replace(b"zombie_theater", b"other_map")):
            with self.assertRaises(ValueError):
                route.layout(malformed)

    def test_linux_run_discards_queued_reply_and_broadcasts_once(self):
        probe = MagicMock()
        probe.getsockname.return_value = (LOCAL, 12345)
        probe.__enter__.return_value = probe
        self.sock.__enter__.return_value = self.sock
        self.socket.side_effect = [probe, self.sock]
        self.queue = [packet(), packet(), packet(LISTING, LIMITED)]
        self.responses = [packet(LISTING, DIRECTED, peer=(LOCAL, 17476)),
                          packet(LISTING, DIRECTED, peer=(PEER[0], 17477)),
                          packet(LISTING, DIRECTED, flags=32), packet(LISTING, LOCAL)]
        with patch.object(route.sys, "platform", "linux"):
            result = route.run(DEVICE)
        probe.connect.assert_called_once_with(PEER)
        self.sock.setsockopt.assert_any_call(socket.IPPROTO_IP, route.PKTINFO, 1)
        self.sock.bind.assert_called_once_with(("0.0.0.0", 17476))
        self.sock.recv.assert_called_once()
        self.sock.setsockopt.assert_any_call(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.sock.sendto.assert_called_once_with(SEARCH, (DIRECTED, 17476))
        self.assertEqual((result["result"], result["search"], result["reply"]),
                         ("kino", "directed_broadcast", "unicast"))
        for marker in ("PRIVATE", "192.168.", "xxx", "??"):
            self.assertNotIn(marker, json.dumps(result) + self.output.getvalue())

    def test_no_send_without_two_identical_broadcasts_on_the_same_route(self):
        for invalid in ([], [packet()], [packet(), packet(SEARCH[:-1])],
                        [packet(), packet(SEARCH[:-1] + b"!")], [packet(), packet(target=LOCAL)],
                        [packet(), packet(target=LIMITED)], [packet(), packet(target=PEER[0])],
                        [packet(), packet(flags=32)], [packet(), packet(peer=(LOCAL, 17476))]):
            self.queue = invalid
            result = self.measure()
            self.assertIn(result["result"], ("no_pair", "unexpected_search", "inconsistent"))
        self.answer.assert_not_called()
        self.sock.sendto.assert_not_called()

    def test_refusal_and_expiry_prevent_broadcast(self):
        for choice, age in (("", 0), ("n", 0), ("o", 90)):
            self.queue = [packet(), packet()]
            def confirm():
                self.now += age
                return choice
            self.answer.side_effect = confirm
            self.assertEqual(self.measure()["result"], "cancelled_or_expired")
        self.sock.sendto.assert_not_called()

    def test_busy_or_slow_queue_prevents_broadcast(self):
        self.queue = [packet()] * 132
        self.assertEqual(self.measure()["result"], "queue_busy")
        self.queue = [packet()] * 3
        def delayed_drain(size):
            self.now += 90
            return self.queue.pop(0)[0][:size]
        self.sock.recv.side_effect = delayed_drain
        self.assertEqual(self.measure()["result"], "cancelled_or_expired")
        self.sock.sendto.assert_not_called()

    def test_search_and_reply_deadlines_are_exclusive(self):
        for duration in (60, 4):
            self.now = 0
            self.queue = [packet()]
            def late_read(*args):
                self.now += duration
                return self.queue.pop(0)
            self.sock.recvmsg.side_effect = late_read
            self.assertEqual(list(route.receive(self.sock, PEER, LOCAL, DEVICE.network, duration)), [])
        self.sock.sendto.assert_not_called()

    def test_no_reply_never_retries_or_falls_back_to_unicast(self):
        self.queue = [packet(target=LIMITED)] * 2
        self.assertEqual(self.measure(), {"result": "no_reply", "search": "limited_broadcast"})
        self.assertEqual(self.now, 4)
        self.sock.sendto.assert_called_once_with(SEARCH, (DIRECTED, 17476))

    def test_wrong_platform_or_subnet_never_opens_socket(self):
        with patch.object(route.sys, "platform", "win32"), self.assertRaises(ValueError):
            route.run(DEVICE)
        with patch.object(route.sys, "platform", "linux"):
            for value in ("192.168.10.2/23", "192.168.10.63/27", "192.168.10.32/27",
                          "192.168.10.2/31", "127.0.0.2/24", "8.8.8.8/24"):
                with self.assertRaises(ValueError):
                    route.run(ipaddress.IPv4Interface(value))
        self.socket.assert_not_called()


if __name__ == "__main__":
    unittest.main()
