"""Synthetic lobby and search. No actual game, log or UDP sockets."""

import base64
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tools.lan_bridge import connected_listing as listing, connected_party as party, discovery


HOST, GUEST = "192.168.22.23", "192.168.22.24"
PEER = (GUEST, 17476)
STATE = HOST, 24, 2, 98, 1024
QUERY = bytes.fromhex("0004 ffffffff 32676574696e666f 20 787878 ff55")
ROUTE = socket.inet_aton(HOST) + b"\x02\x0c" + bytes(12) + bytes.fromhex("cb00712a 49bc 01")
PACKET = (discovery.INFO_RESPONSE +
          rb"\protocol\3141\hostname\PERSONAL\challenge\xxx\game\\clients\2\com_maxclients\4"
          rb"\mapname\zombie_theater\gametype\zom\hw\1\secid\0011223344556677"
          rb"\seckey\0123456789abcdef0123456789abcdef\hostaddr" + b"\\" + base64.b64encode(ROUTE))
RESTORED = (b'"com_useRawUDP" is: "0^7" default: "0^7"\n'
            b'"onlinegame" is: "1^7" default: "0^7"\n'
            b'"systemlink" is: "0^7" default: "0^7"\n'
            b'"party_playerCount" is: "2^7" default: "0^7"\n'
            b'"party_host" is: "1^7" default: "0^7"\n')
ACCEPTED = b"Accepting incoming party member PRIVATE\n"
THREE = b'"party_playerCount" is: "3^7" default: "0^7"\n'


class ConnectedPartyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.out = stack.enter_context(redirect_stdout(StringIO()))
        path = Path(stack.enter_context(tempfile.TemporaryDirectory()), "console.log")
        self.path = path
        path.write_bytes(RESTORED)
        self.start = listing.party_events.begin(path)
        path.write_bytes(RESTORED * 2)
        stack.enter_context(patch.object(listing, "log_path", return_value=path))
        stack.enter_context(patch.object(socket, "SO_EXCLUSIVEADDRUSE", 4, create=True))
        self.owner = stack.enter_context(patch.object(party.host_transport, "local_owner", return_value=98))
        self.relay = stack.enter_context(patch.object(party.select_host, "relay_console_session", return_value={}))
        self.sockets = stack.enter_context(patch.object(socket, "socket"))
        raw = [MagicMock() for _ in range(3)]
        self.sockets.side_effect = raw
        self.route, self.endpoint, self.listener = [s.__enter__.return_value for s in raw]
        self.route.getsockname.return_value = (HOST, 49100)
        self.endpoint.getsockname.return_value = (HOST, 49101)
        self.listener.sendto.side_effect = lambda data, peer: len(data)

    def tearDown(self):
        for value in (HOST, GUEST, "PERSONAL", "001122334455", "0123456789abcdef"):
            self.assertNotIn(value, self.out.getvalue())

    def trial(self, guest=GUEST, age=0):
        return party.trial(PACKET, STATE, self.start, party.time.monotonic() - age, guest)

    def append(self, data):
        with self.path.open("ab") as stream:
            stream.write(data)

    def test_check_only_has_no_network_or_relay(self):
        self.assertEqual(self.trial(None), {"stage": "local_translation_only", "bytes": 261, "sent": 0})
        self.sockets.assert_not_called()
        self.relay.assert_not_called()

    def test_compare_two_native_windows_never_returns_invitation_details(self):
        for value, expected in ((b"0011223344556677", "unchanged"), (b"d" * 16, "changed"),
                                (b"0" * 16, "zero_reference"), (None, "inconclusive")):
            def probe(*, on_lan_window, verified_party, previous):
                self.assertTrue(on_lan_window)
                packet = PACKET
                if previous is not None:
                    self.assertEqual(previous, (STATE, self.start))
                    if value is None:
                        return {"result": "timeout"}
                    packet = packet.replace(b"0011223344556677", value)
                return {"trial": verified_party(packet, STATE, self.start, party.time.monotonic())}

            with self.subTest(expected=expected), patch.object(listing, "probe", side_effect=probe) as mock:
                self.assertEqual(party.compare_windows(), {"windows_attempted": 2,
                                                           "listing_reference": expected, "console_sent": 0})
                self.assertEqual(mock.call_count, 2)
        self.relay.assert_not_called()
        self.sockets.assert_not_called()

    def test_compare_requires_same_host_and_uninterrupted_interval(self):
        def again():
            return listing.probe(on_lan_window=True, previous=(STATE, self.start))

        with patch.object(listing, "snapshot", return_value=(*STATE[:-1], 2048)):
            with self.assertRaises(ValueError):
                again()
        self.sockets.assert_not_called()
        self.listener.getsockname.return_value = (HOST, 49102)
        self.append(b"Calling Party_StopParty\n" + RESTORED)
        with (patch.object(listing, "snapshot", return_value=STATE),
              patch.object(listing, "await_raw", return_value=(self.path, listing.party_events.begin(self.path))),
              self.assertRaises(ValueError)):
            again()
        self.endpoint.sendto.assert_not_called()

    def test_fresh_valid_query_from_one_endpoint_only(self):
        self.listener.recvfrom.side_effect = [
            (QUERY, (HOST, 17476)), (QUERY, (GUEST, 3074)), (QUERY[:-1], PEER),
            (QUERY, PEER), (QUERY, PEER)]
        result = self.trial()
        self.assertEqual(result["sent"], 1)
        self.assertEqual(result["ps5_discovery"]["query"]["command"], "2getinfo xxx")
        self.assertEqual(result["ps5_discovery"]["reply"]["protocol"], 3145)
        self.assertNotIn("00112233", repr(result))
        self.assertIsNone(result["post_listing_count"])
        self.listener.sendto.assert_called_once_with(party.translate(PACKET, HOST, 49101), PEER)
        self.assertEqual(self.listener.recvfrom.call_count, 4)
        self.relay.assert_called_once()
        self.assertEqual(self.relay.call_args.args[:2], (self.endpoint, GUEST))
        self.assertEqual(self.relay.call_args.kwargs, {"loopback": True, "allow_retries": True})

    def test_no_discovery_response_without_valid_search(self):
        self.listener.recvfrom.side_effect = socket.timeout
        self.assertEqual(self.trial()["sent"], 0)
        self.listener.sendto.assert_not_called()
        self.relay.assert_not_called()

    def test_direct_uses_only_the_game_port_and_one_discovery_socket(self):
        # Direct mode creates the route probe and listener only.
        listener = self.endpoint
        listener.recvfrom.side_effect = [(QUERY, (HOST, 17476)), (QUERY, PEER), (QUERY, PEER)]
        listener.sendto.side_effect = lambda data, peer: len(data)
        result = party.trial(PACKET, STATE, self.start, party.time.monotonic(), GUEST, direct=True)
        summary = result.pop("ps5_discovery")
        self.assertEqual(summary["query"]["bytes"], 20)
        self.assertEqual(summary["reply"]["clients"], 2)
        self.assertNotIn("PERSONAL", repr(summary))
        self.assertEqual(result, {"stage": "direct_listing_sent", "sent": 1, "session_observed": False})
        self.assertEqual(self.sockets.call_count, 2)
        listener.bind.assert_called_once_with(("0.0.0.0", 17476))
        listener.sendto.assert_called_once_with(party.translate(PACKET, HOST, 3074), PEER)
        self.route.sendto.assert_not_called()
        self.relay.assert_not_called()

    def test_no_direct_probe_with_a_relay_observer(self):
        with patch.object(listing, "probe") as probe, redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                party.main(["--confirm-connected-kino", "--direct-console", GUEST, "--witness"])
            probe.assert_not_called()
        self.sockets.assert_not_called()

    def test_missing_and_stale_host_readbacks_do_not_qualify(self):
        for extra in (b"", RESTORED[:-1], RESTORED + b"Calling Party_StopParty\n",
                      RESTORED + b"]systemlink 1\n", RESTORED.replace(b'"2^7"', b'"1^7"')):
            self.path.write_bytes(RESTORED + extra)
            with self.assertRaises(ValueError):
                self.trial()
        self.sockets.assert_not_called()

    def test_return_requires_a_single_ordered_readback(self):
        lines = RESTORED.splitlines(keepends=True)
        for i in range(len(lines) - 1):
            swapped = lines.copy()
            swapped[i], swapped[i + 1] = lines[i + 1], lines[i]
            with self.subTest(swap=i), self.assertRaises(ValueError):
                self.path.write_bytes(RESTORED + b"".join(swapped))
                self.trial(None)
        with self.assertRaises(ValueError):
            self.path.write_bytes(RESTORED + lines[0] + RESTORED)
            self.trial(None)

    def test_room_transitions_after_readback_invalidate_before_publication(self):
        for event in (b"^7CL_ConnectParty() was called, calling Party_StopParty\r\n",
                      b"Calling PartyClient_JoinParty() PRIVATE\n",
                      b"Calling dwCreateSession PRIVATE\n", b"Calling Party_Stop",
                      b"SessionID changed as well\n", b"Failed to retrieve session create status\n",
                      b"Failed to retrieve session update status\n", b"DW session update error 1\n",
                      b"EXE_ERROR_MODIFYING_SESSION\n", b"SESSION CREATE ERROR 1\n",
                      ACCEPTED, THREE):
            with self.subTest(event=event), self.assertRaises(ValueError):
                self.path.write_bytes(RESTORED * 2 + event)
                self.trial(None)
        self.path.write_bytes(RESTORED * 2 + b"Session modify complete\nSESSION CREATE ERROR 0\n")
        self.assertEqual(self.trial(None)["stage"], "local_translation_only")
        self.sockets.assert_not_called()

    def test_member_admitted_while_waiting_for_search_blocks_response(self):
        def search(_):
            self.append(ACCEPTED)
            return QUERY, PEER

        self.listener.recvfrom.side_effect = search
        with self.assertRaises(ValueError):
            self.trial()
        self.listener.sendto.assert_not_called()
        self.relay.assert_not_called()

    def test_relay_allows_a_stable_third_player_only_after_publication(self):
        def relay(sock, guest, end, path, check, **kwargs):
            self.listener.sendto.assert_called_once()
            self.append(ACCEPTED)
            self.assertIsNone(check())
            self.append(THREE)
            self.assertEqual(check(), 3)
            self.append(THREE)
            self.assertEqual(check(), 3)
            valid = self.path.read_bytes()
            for event in (THREE.replace(b"3^7", b"2^7"), THREE.replace(b"3^7", b"4^7"),
                          b"Calling Party_StopParty\n", b"SessionID changed as well\n"):
                with self.subTest(event=event), self.assertRaises(ValueError):
                    self.path.write_bytes(valid + event)
                    check()
            self.path.write_bytes(valid)
            return {}

        self.listener.recvfrom.return_value = (QUERY, PEER)
        self.relay.side_effect = relay
        result = self.trial()
        self.assertEqual(result["sent"], 1)
        self.assertEqual(result["post_listing_count"], 3)
        self.relay.assert_called_once()

    def test_reset_after_last_relay_check_invalidates_the_result(self):
        def relay(sock, guest, end, path, check, **kwargs):
            self.append(THREE)
            self.assertEqual(check(), 3)
            self.append(b"Calling Party_StopParty\n")
            return {}

        self.listener.recvfrom.return_value = (QUERY, PEER)
        self.relay.side_effect = relay
        with self.assertRaises(ValueError):
            self.trial()
        self.relay.assert_called_once()

    def test_unrelated_or_off_lan_console_never_receives_invitation(self):
        for peer in (HOST, "192.168.23.1", "127.0.0.1", "192.168.22.255", "203.0.113.1"):
            with self.assertRaises(ValueError):
                self.trial(peer)
        self.sockets.assert_not_called()

    def test_expired_listing_does_not_open_search(self):
        with self.assertRaises(ValueError):
            self.trial(age=100)
        self.listener.bind.assert_not_called()
        self.listener.sendto.assert_not_called()

    def test_lost_ownership_at_search_blocks_reply(self):
        self.owner.side_effect = [98, 99]
        self.listener.recvfrom.return_value = (QUERY, PEER)
        with self.assertRaises(ValueError):
            self.trial()
        self.listener.sendto.assert_not_called()
        self.relay.assert_not_called()

    def test_anonymous_route_summary(self):
        result = listing.summarize(PACKET, HOST)
        self.assertEqual(result["route_shape"], [["host", "session"], ["unused", "zero"],
                                                 ["unused", "zero"], ["other", "other"]])
        self.assertNotIn("PERSONAL", repr(result))
        self.assertNotIn("001122334455", repr(result))
        self.assertNotIn("203.0.", repr(result))

    def test_witness_uses_reserved_source_and_its_own_deadline(self):
        guard = MagicMock()
        guard_end = party.time.monotonic() + 32
        self.listener.recvfrom.return_value = (QUERY, PEER)

        def fake_observer(guest, *, local_probe, console_relay):
            self.assertIsNone(guest)
            self.assertTrue(console_relay)
            return {"relay": local_probe(guard, guard_end)}

        with patch.object(party.observe_invitation, "observe", side_effect=fake_observer):
            result = party.run_trial(PACKET, STATE, self.start, party.time.monotonic(), GUEST, True)
        self.assertEqual(result["relay"]["sent"], 1)
        self.assertIs(self.relay.call_args.kwargs["observer_socket"], guard)
        self.assertEqual(self.relay.call_args.args[2], guard_end)

    def test_no_send_without_time_for_the_observed_join(self):
        now = party.time.monotonic()
        with self.assertRaises(ValueError):
            party.trial(PACKET, STATE, self.start, now, GUEST,
                        observer_socket=MagicMock(), observer_end=now + 20)
        self.listener.bind.assert_not_called()
        self.listener.sendto.assert_not_called()
        self.relay.assert_not_called()

    def test_whole_lan_window_requires_readbacks_before_and_after(self):
        guard, listener, route = self.route, self.endpoint, self.listener
        route.getsockname.return_value = HOST, 49100
        listener.recvfrom.return_value = PACKET, (HOST, listing.PORT)
        before = (b'"onlinegame" is: "0" default: "0"\n'
                  b'"systemlink" is: "1" default: "0"\n'
                  b'"com_useRawUDP" is: "1" default: "0"\n')

        def query(data, destination):
            self.assertEqual(data, discovery.PARTY_QUERY)
            self.assertEqual(destination, (HOST, 28960))
            self.append(RESTORED)
            return len(data)

        listener.sendto.side_effect = query
        with (patch.object(listing, "snapshot", return_value=STATE),
              patch.object(listing.time, "sleep", side_effect=lambda _: self.append(before))):
            party.main(["--confirm-connected-kino", "--check-only"])
        self.assertIn("local_translation_only", self.out.getvalue())
        self.assertIn('"online_host_restored": true', self.out.getvalue())
        guard.sendto.assert_not_called()
        listener.sendto.assert_called_once()
        self.relay.assert_not_called()
