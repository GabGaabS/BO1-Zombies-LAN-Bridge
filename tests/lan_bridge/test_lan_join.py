"""Synthetic LAN discovery and selection. Sockets and time are mocked."""

import contextlib
import io
import json
import socket
import unittest
from unittest.mock import MagicMock, call, patch

from tools.lan_bridge import compat, discovery, kino, lobby


DEVICE = compat.lan_interface("192.168.10.50/27")
PEER = (str(DEVICE.ip), 17476)
BROADCAST = ("192.168.10.63", 17476)
SEARCH = discovery.FRAMED_GETINFO_PREFIX + discovery.lan_checksum(discovery.FRAMED_GETINFO_PREFIX[2:])
HOST = discovery.INFO_RESPONSE + b"\\".join(
    part for pair in {**kino.PUBLIC_KINO, b"clients": b"1"}.items() for part in pair)
LISTING = kino.discovery_listing(HOST, discovery.T5_PROTOCOL, console_discovery=True)
SETTINGS = (lobby.RESPONSE + b' "" "T5ZR-local-test" "zombie_theater" "zom" PRIVATE').ljust(82, b"x")


class LanJoinTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        enter = stack.enter_context
        self.socket = enter(patch("socket.socket", side_effect=AssertionError("network")))
        self.output = enter(contextlib.redirect_stderr(io.StringIO()))
        self.front, self.upstream = MagicMock(), MagicMock()
        self.now = 0
        enter(patch.object(lobby.time, "monotonic", side_effect=lambda: self.now))
        enter(patch.object(lobby.time, "sleep", side_effect=self.advance))

    def advance(self, seconds):
        self.now += seconds

    def serve(self, events):
        """A missing source denotes a packet from the connected T5 socket."""
        def ready(readers, writers, errors, timeout):
            if not events or events[0][0] > self.now + timeout:
                self.advance(timeout)
                return [], [], []
            at, packet, source = events.pop(0)
            self.now = max(at, self.now)
            if source is None:
                self.upstream.recv.return_value = packet
                return [self.upstream], [], []
            self.front.recvfrom.return_value = (packet, source)
            return [self.front], [], []

        with patch.object(lobby.select, "select", side_effect=ready):
            result = lobby.serve(self.front, self.upstream, PEER, lobby.Window(0, HOST, LISTING),
                                 discovery_target=BROADCAST)
        self.assertFalse(events)
        self.socket.assert_not_called()
        self.assertNotIn("PRIVATE", json.dumps(result) + self.output.getvalue())
        return result

    def test_only_discovery_broadcasts_even_when_transport_repeats_the_listing(self):
        result = self.serve([
            (0, SEARCH, PEER), (0.2, HOST, None),
            (1, lobby.REQUEST, PEER), (1.1, HOST, None), (1.2, SETTINGS, None),
            (2, b"PRIVATE_CLIENT", PEER), (2.1, b"PRIVATE_SERVER", None),
            (3, SEARCH, PEER), (3.1, LISTING, None), (4, lobby.DISCONNECT, None),
        ])
        self.assertEqual(result["phase"], "transport")
        self.assertEqual(result["counts"]["search_during_transport"], 1)
        self.assertEqual(self.front.sendto.call_args_list, [
            call(LISTING, BROADCAST), call(SETTINGS, PEER), call(b"PRIVATE_SERVER", PEER),
            call(LISTING, PEER), call(lobby.DISCONNECT, PEER)])
        self.assertEqual(self.upstream.send.call_args_list, [
            call(discovery.T5_QUERY), call(discovery.T5_QUERY), call(lobby.REQUEST), call(b"PRIVATE_CLIENT")])

    def test_invalid_queries_other_peers_and_fourth_search_cannot_broadcast(self):
        bad_checksum = SEARCH[:-1] + bytes([SEARCH[-1] ^ 1])
        result = self.serve([
            (0, bad_checksum, PEER), (0.1, SEARCH[:-1], PEER),
            (0.2, SEARCH, (PEER[0], 17477)), (0.3, SEARCH, ("192.168.10.51", 17476)),
            (0.4, lobby.REQUEST, PEER), (0.5, HOST, None),
            (1, SEARCH, PEER), (1.2, HOST, None), (1.3, SEARCH, PEER),
            (2, SEARCH, PEER), (2.2, HOST, None), (3, SEARCH, PEER), (3.2, HOST, None),
            (4, SEARCH, PEER), (5, lobby.DISCONNECT, PEER),
        ])
        self.assertEqual(result["counts"]["ignored_searches"], 2)
        self.assertEqual(result["counts"]["limited_searches"], 1)
        self.assertEqual(result["counts"]["request_without_recent_listing"], 1)
        self.assertEqual(self.upstream.send.call_args_list, [call(discovery.T5_QUERY)] * 3)
        self.assertEqual(self.front.sendto.call_args_list, [call(LISTING, BROADCAST)] * 3)

    def test_changed_host_never_triggers_a_broadcast(self):
        result = self.serve([(0, SEARCH, PEER), (0.2, HOST.replace(b"T5ZR", b"OTHER"), None)])
        self.assertEqual(result["stop_reason"], "host_changed")
        self.front.sendto.assert_not_called()

    def test_run_rejects_nonpublic_or_unexpected_profiles_before_binding(self):
        private = LISTING[:-2] + b"\\secid\\PRIVATE"
        private += discovery.lan_checksum(private[2:])
        with patch.object(kino, "check_route", return_value=PEER):
            for host, listing in ((HOST, private), (HOST, LISTING[:-2]), (HOST, SETTINGS),
                                  (HOST.replace(b"T5ZR", b"OTHER"), LISTING),
                                  (HOST.replace(b"clients\\1", b"clients\\0"), LISTING),
                                  (HOST + b"\\secid\\PRIVATE", LISTING)):
                with self.subTest(host=host, listing=listing), self.assertRaises(ValueError):
                    lobby.run(host, listing, DEVICE, public_broadcast=True)
        self.socket.assert_not_called()

    def test_run_uses_the_peer_subnet_for_public_discovery_only(self):
        status = MagicMock()
        self.socket.side_effect = [self.front, self.upstream, status]
        for sock in (self.front, self.upstream, status):
            sock.__enter__.return_value = sock
        with patch.object(kino, "check_route", return_value=PEER), patch.object(lobby, "serve", return_value={}) as run:
            lobby.run(HOST, LISTING, DEVICE, public_broadcast=True)
        self.assertEqual(run.call_args.args[2], PEER)
        self.assertEqual(run.call_args.kwargs["discovery_target"], BROADCAST)
        self.front.setsockopt.assert_any_call(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for sock in (self.upstream, status):
            sock.connect.assert_called_once_with(lobby.SERVER)
            sock.setsockopt.assert_not_called()


if __name__ == "__main__":
    unittest.main()
