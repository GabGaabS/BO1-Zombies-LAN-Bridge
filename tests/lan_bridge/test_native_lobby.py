"""Synthetic T5 probes. Mock the Linux socket API even on Windows."""

from contextlib import redirect_stdout
from io import StringIO
from ipaddress import IPv4Address
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, call, patch

from tools.lan_bridge.lan_menu import native_lobby as lobby


LOCAL = IPv4Address("192.168.22.2")
PEER = ("192.168.22.10", 28964)
OOB = b"\xff" * 4
HEADER = OOB + b"infoResponse\n"
KINO = OOB + b'connectRes "mods/t5zr_party" "Kino-1234abcd" "frontend" "zom"'
MISSING = "infoResponse protocol- mapname- clients- com_maxclients- hostaddr- secid- seckey-"
FULL = "infoResponse protocol+ mapname+ clients+ com_maxclients+ hostaddr+ secid+ seckey+"
TRUNCATED = 32


def pktinfo(address):
    # Linux in_pktinfo has an interface index, a local address and the actual destination.
    return (socket.IPPROTO_IP, lobby.PKTINFO, b"\x01\0\0\0" + LOCAL.packed + IPv4Address(address).packed)


def packet(data, target=LOCAL, source=PEER, flags=0):
    return data, [pktinfo(target)], flags, source


class NativeLobbyTest(unittest.TestCase):
    def setUp(self):
        self.route, self.udp = MagicMock(), MagicMock()
        for sock in self.route, self.udp:
            sock.__enter__.return_value = sock
        self.route.getsockname.return_value = (str(LOCAL), 45000)
        self.open_socket = Mock(side_effect=[self.route, self.udp])
        network = SimpleNamespace(socket=self.open_socket, AF_INET=socket.AF_INET,
                                  SOCK_DGRAM=socket.SOCK_DGRAM, IPPROTO_IP=socket.IPPROTO_IP,
                                  MSG_TRUNC=TRUNCATED, timeout=socket.timeout,
                                  CMSG_SPACE=lambda size: size + 16)
        self.clock = Mock(return_value=20.0)
        patches = (patch.object(lobby, "socket", network),
                   patch.object(lobby, "time", SimpleNamespace(monotonic=self.clock)))
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_only_field_presence_survives(self):
        body = (rb"hostname\PRIVATE\PROTOCOL\3141\mapname\map_private\clients\0\com_maxclients\4"
                rb"\HostAddr\192.0.2.33\secid\opaque_id\seckey\opaque_value")
        for data in (body, b"\\" + body + b"\x00", body + b"\nPRIVATE"):
            self.assertEqual(lobby.describe(HEADER + data), FULL)
        self.assertEqual(lobby.describe(HEADER + rb"\secid\\seckey\\hostname\PRIVATE"), MISSING)
        self.assertEqual(lobby.describe(HEADER + rb"\secid\PRIVATE"), MISSING.replace("secid-", "secid+"))

    def test_malformed_or_oversized_data_never_echoed(self):
        largest = HEADER + b"x\\" + b"v" * (1024 - len(HEADER) - 2)
        self.assertEqual(lobby.describe(largest), MISSING)
        for data in (b"", b"infoResponse\nPRIVATE", OOB + b"infoResponse",
                     OOB + b"other\nPRIVATE", largest + b"!"):
            self.assertEqual(lobby.describe(data), "other")
        pairs = b"\\".join(f"k{i}\\PRIVATE".encode() for i in range(32))
        self.assertEqual(lobby.describe(HEADER + pairs), MISSING)
        for body in (b"", rb"key", rb"\foo\PRIVATE\orphan", rb"\secid\x\SECID\y",
                     rb"\0bad\PRIVATE", b"x" * 32 + rb"\PRIVATE", pairs + rb"\k32\PRIVATE"):
            self.assertEqual(lobby.describe(HEADER + body), "infoResponse unparsed")

    def test_unicast_and_both_broadcast_addresses(self):
        self.assertEqual(lobby.destination([pktinfo(LOCAL)], LOCAL), "unicast")
        for target in ("192.168.22.255", "255.255.255.255"):
            self.assertEqual(lobby.destination([pktinfo(target)], LOCAL), "broadcast")
        level, kind, value = pktinfo(LOCAL)
        bad = [(level + 1, kind, value), (level, kind + 1, value),
               (level, kind, value[:-1]), pktinfo("192.168.23.255")]
        self.assertEqual(lobby.destination([], LOCAL), "unknown")
        self.assertEqual(lobby.destination(bad, LOCAL), "unknown")
        self.assertEqual(lobby.destination(bad + [pktinfo(LOCAL)], LOCAL), "unicast")

    def test_source_address_port_and_truncation_are_checked(self):
        self.udp.recvmsg.side_effect = [
            packet(b"other", source=("192.168.22.11", PEER[1])),
            packet(b"other", source=(PEER[0], PEER[1] + 1)),
            packet(b"other", flags=TRUNCATED),
            packet(HEADER + rb"hostname\PRIVATE"),
        ]
        result = lobby.ask(self.udp, PEER, LOCAL, b"getinfo xxx")
        self.assertEqual(result, "unicast " + MISSING)
        self.assertEqual(self.udp.recvmsg.call_count, 4)
        self.udp.sendto.assert_called_once_with(OOB + b"getinfo xxx", PEER)

    def test_unrelated_packets_do_not_extend_two_second_window(self):
        self.clock.side_effect = [20.0, 20.0, 21.25, 22.0]
        self.udp.recvmsg.return_value = packet(b"PRIVATE", source=(PEER[0], 1234))
        self.assertEqual(lobby.ask(self.udp, PEER, LOCAL, b"getinfo xxx"), "timeout")
        self.assertEqual(self.udp.settimeout.call_args_list, [call(2.0), call(0.75)])
        self.assertEqual(self.udp.recvmsg.call_count, 2)
        self.assertEqual(self.udp.sendto.call_count, 1)

    def test_two_unicast_requests_even_after_a_timeout(self):
        self.udp.recvmsg.side_effect = [socket.timeout(), packet(HEADER + rb"\hostaddr\PRIVATE",
                                                                "192.168.22.255")]
        output = StringIO()
        with redirect_stdout(output):
            lobby.compare(PEER[0])
        self.route.connect.assert_called_once_with(PEER)
        self.route.sendto.assert_not_called()
        self.udp.connect.assert_not_called()
        self.udp.bind.assert_called_once_with(("0.0.0.0", 28964))
        self.udp.setsockopt.assert_called_once_with(socket.IPPROTO_IP, lobby.PKTINFO, 1)
        self.assertEqual(self.udp.sendto.call_args_list,
                         [call(OOB + b"getinfo xxx", PEER), call(OOB + b"2getinfo xxx", PEER)])
        self.assertEqual(output.getvalue().splitlines(), [
            "getinfo timeout", "2getinfo broadcast " + MISSING.replace("hostaddr-", "hostaddr+")])
        for sock in self.route, self.udp:
            sock.__exit__.assert_called_once()

    def test_invalid_peers_rejected_before_opening_a_socket(self):
        for address in ("invalid", "::1", "127.0.0.1", "169.254.1.1", "192.0.2.15", "8.8.8.8",
                        "172.32.0.1", "192.168.22.0", "192.168.22.255", "255.255.255.255"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                lobby.compare(address)
        self.open_socket.assert_not_called()

    def test_isolated_measurement_sends_only_one_party_request(self):
        self.udp.recvmsg.side_effect = socket.timeout()
        with redirect_stdout(StringIO()) as output:
            lobby.compare(PEER[0], party_only=True)
        self.assertEqual(output.getvalue(), "2getinfo timeout\n")
        self.udp.sendto.assert_called_once_with(OOB + b"2getinfo xxx", PEER)

    def test_debug_event_indicates_dispatch_and_never_admission(self):
        from tools.lan_bridge.lan_menu import run
        from tools.lan_bridge.lan_menu.read_guest import events
        data = (b"]2getinfo xxx\n^3oob: 2getinfo from 192.0.2.7\r\n"
                b"oob: getinfo from 192.0.2.7\n"
                b"oob: 2getinfo from 192.0.2.7 PRIVATE\n"
                b"oob: 2getinfo from 192.0.2.7")
        self.assertEqual(list(events(data)), [(2, "lan_party_query")])
        seen = set()
        self.assertEqual(list(run.new_host_events(data, seen)), [run.HOST_EVENTS["lan_party_query"]])
        self.assertEqual(list(run.new_host_events(data, seen)), [])

    def test_wrong_local_route_refused_before_sending(self):
        for local in ("192.168.23.2", PEER[0], "192.168.22.0", "192.168.22.255"):
            self.open_socket.side_effect = [self.route]
            self.route.getsockname.return_value = (local, 48000)
            with self.subTest(local=local), self.assertRaises(ValueError):
                lobby.compare(PEER[0])
        self.route.sendto.assert_not_called()
        self.udp.sendto.assert_not_called()

    def test_control_queries_discovery_only_after_unicast_kino_settings(self):
        self.udp.recvmsg.side_effect = [packet(KINO + b" PRIVATE"), packet(HEADER + rb"hostname\PRIVATE")]
        output = StringIO()
        with redirect_stdout(output):
            lobby.compare(PEER[0], control=True)
        self.assertEqual(self.udp.sendto.call_args_list,
                         [call(OOB + b"connectReq", PEER), call(OOB + b"2getinfo xxx", PEER)])
        self.assertEqual(output.getvalue().splitlines(), [
            "connectReq unicast connectRes kino_frontend", "2getinfo unicast " + MISSING])

    def test_control_refuses_ambiguous_destinations_or_wrong_profiles(self):
        for reply in (socket.timeout(), packet(b"other"), packet(KINO, "255.255.255.255"),
                      packet(KINO, "192.168.22.7"), packet(KINO.replace(b"1234abcd", b"PRIVATE")),
                      packet(KINO.replace(b"frontend", b"zombie_theater")),
                      packet(KINO.replace(b"t5zr_party", b"other")),
                      packet(KINO.replace(b"zom", b"other")), packet(KINO + b"suffix"),
                      packet(KINO + b"\x00" + b"x" * 1024)):
            self.open_socket.side_effect = [self.route, self.udp]
            self.udp.sendto.reset_mock()
            self.udp.recvmsg.side_effect = [reply]
            output = StringIO()
            with redirect_stdout(output):
                lobby.compare(PEER[0], control=True)
            self.udp.sendto.assert_called_once_with(OOB + b"connectReq", PEER)
            self.assertEqual(len(output.getvalue().splitlines()), 1)
            self.assertNotIn("PRIVATE", output.getvalue())
            self.assertNotIn("1234abcd", output.getvalue())
