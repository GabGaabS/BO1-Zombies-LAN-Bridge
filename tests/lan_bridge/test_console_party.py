"""Synthetic session fixtures only. No live socket, log, or saved packet."""
import base64
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from ipaddress import IPv4Address
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from tools.lan_bridge.lan_menu import select_host as pick
from tools.lan_bridge import discovery as d


HOST = "192.168.22.23"
GUEST = "192.168.22.99"
LABEL = "Kino-1234abcd"
ARGS = ("kino_lan_party_1234abcd", HOST, GUEST, LABEL)
PEER = (GUEST, pick.framed.PORT)
SEARCH = d.FRAMED_GETINFO_PREFIX + d.lan_checksum(d.PARTY_QUERY)
PORT = (3074).to_bytes(2, "little")
LOCAL = IPv4Address(HOST).packed + PORT
UNUSED = bytes((0, 255, 0, 255, 0, 0))
ROUTE = LOCAL + UNUSED * 2 + IPv4Address("127.0.0.1").packed + PORT + b"\x01"
IDENT, INVITE = b"Aa" * 8, b"Bb" * 16
FRESH = pick.fresh_listing


def listing(**changes):
    values = {**d.PARTY_PROFILE, b"clients": b"1", b"hw": b"1", b"extra": b"PRIVATE",
              b"hostaddr": base64.b64encode(ROUTE), b"secid": IDENT, b"seckey": INVITE}
    values.update({k.encode(): v for k, v in changes.items()})
    return d.INFO_RESPONSE + b"\\" + b"\\".join(x for pair in values.items() for x in pair)


class ConsolePartyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.out = stack.enter_context(redirect_stdout(StringIO()))
        self.checked = stack.enter_context(patch.object(pick, "checked_host", return_value=LABEL))
        self.fresh = stack.enter_context(patch.object(pick, "fresh_listing", return_value=listing()))
        self.sockets = stack.enter_context(patch.object(pick.socket, "socket"))
        self.clock = stack.enter_context(patch.object(pick.time, "monotonic", return_value=0))
        route, listener = MagicMock(), MagicMock()
        self.sockets.side_effect = [route, listener]
        self.route = route.__enter__.return_value
        self.route.getsockname.return_value = (HOST, 34567)
        self.lan = listener.__enter__.return_value
        self.lan.recvfrom.return_value = SEARCH, PEER
        self.lan.sendto.side_effect = lambda data, peer: len(data)

    def tearDown(self):
        for secret in (HOST, GUEST, LABEL, "PRIVATE", IDENT.decode(), INVITE.decode()):
            self.assertNotIn(secret, self.out.getvalue())

    def test_receive_trial_waits_for_calibration_before_any_announcement(self):
        sender = MagicMock()
        sender.__enter__.return_value = sender
        sender.getsockname.return_value = ("127.0.0.1", 51002)
        self.sockets.side_effect = [sender]
        with patch.object(pick, "os") as platform, \
                patch.object(pick.socket, "SO_EXCLUSIVEADDRUSE", 4, create=True), \
                patch.object(pick, "wait_for_observer", side_effect=ValueError("not ready")) as wait, \
                patch.object(pick, "console_trial") as trial:
            platform.name = "nt"
            with self.assertRaisesRegex(ValueError, "not ready"):
                pick.console_receive_trial(*ARGS)
            wait.assert_called_once_with(51002)
            trial.assert_not_called()
        sender.bind.assert_called_once_with(("127.0.0.1", 0))
        sender.__exit__.assert_called_once()
        sender.sendto.assert_not_called()

    def test_receive_trial_passes_same_sender_and_deadline(self):
        sender = MagicMock()
        sender.__enter__.return_value = sender
        sender.getsockname.return_value = ("127.0.0.1", 51002)
        self.sockets.side_effect = [sender]
        with patch.object(pick, "os") as platform, \
                patch.object(pick.socket, "SO_EXCLUSIVEADDRUSE", 4, create=True), \
                patch.object(pick, "wait_for_observer", return_value=110), \
                patch.object(pick, "console_trial") as trial:
            platform.name = "nt"
            pick.console_receive_trial(*ARGS)
            trial.assert_called_once_with(*ARGS, loopback=True, allow_retries=True,
                                          observer_socket=sender, deadline=110)
        sender.__exit__.assert_called_once()

    def test_receive_control_checks_one_local_reply_without_announcement(self):
        peer = ("127.0.0.1", pick.PORT)
        sender = self.route
        sender.getsockname.return_value = ("127.0.0.1", 51002)
        sender.recvfrom.return_value = (pick.settings_prefix(LABEL), peer)
        with patch.object(pick, "os") as platform, \
                patch.object(pick.socket, "SO_EXCLUSIVEADDRUSE", 4, create=True), \
                patch.object(pick, "wait_for_observer", return_value=110), \
                patch.object(pick, "console_trial") as trial:
            platform.name = "nt"
            pick.main([*ARGS[:3], "--receive-control", LABEL])
            trial.assert_not_called()
        sender.sendto.assert_called_once_with(pick.lobby.REQUEST, peer)
        self.fresh.assert_not_called()
        self.assertIn("connectRes reçu", self.out.getvalue())

    def prepare_pair(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(pick, "os")).name = "nt"
        stack.enter_context(patch.object(pick.socket, "SO_EXCLUSIVEADDRUSE", 4, create=True))
        self.owner = stack.enter_context(patch.object(pick, "pair_owner", return_value=91))
        self.ready = stack.enter_context(patch.object(pick, "wait_for_observer", return_value=110))
        self.route.getsockname.return_value = ("127.0.0.1", 51002)
        self.lan.getsockname.return_value = ("127.0.0.1", 51003)
        self.lan.recvfrom.return_value = pick.settings_prefix(LABEL), ("127.0.0.1", pick.PORT)
        self.route.recvfrom.side_effect = socket.timeout

    def test_pair_requires_control_and_sends_only_one_local_request_per_source(self):
        self.prepare_pair()
        pick.main([*ARGS[:2], "--receive-pair", LABEL])
        self.ready.assert_called_once_with(51002, 51003)
        for sock, port in ((self.lan, 28964), (self.route, 3074)):
            sock.bind.assert_called_once_with(("127.0.0.1", 0))
            sock.sendto.assert_called_once_with(pick.lobby.REQUEST, ("127.0.0.1", port))
        self.assertIn("aucun retour", self.out.getvalue())
        self.checked.assert_not_called()
        self.fresh.assert_not_called()

    def test_pair_stops_on_bad_control(self):
        self.prepare_pair()
        self.lan.recvfrom.return_value = pick.settings_prefix("Kino-00112233"), ("127.0.0.1", pick.PORT)
        with self.assertRaises(ValueError):
            pick.paired_receive_control(*ARGS[:2], LABEL)
        self.route.sendto.assert_not_called()

    def test_console_witness_reserves_trial_only_for_console_messages(self):
        self.prepare_pair()
        with patch.object(pick, "console_trial") as trial:
            pick.main([*ARGS[:3], "--console-witness", LABEL])
            trial.assert_called_once_with(*ARGS, loopback=True, allow_retries=True,
                                          observer_socket=self.route, deadline=110)
        self.ready.assert_called_once_with(51002, 51003)
        self.lan.sendto.assert_called_once_with(pick.lobby.REQUEST, ("127.0.0.1", 28964))
        self.route.sendto.assert_not_called()

    def test_console_witness_requires_matching_control_endpoint_before_discovery(self):
        self.prepare_pair()
        self.lan.recvfrom.return_value = pick.settings_prefix(LABEL), ("127.0.0.1", 3074)
        with patch.object(pick, "console_trial") as trial, self.assertRaises(ValueError):
            pick.paired_receive_control(*ARGS[:2], LABEL, console=GUEST)
        trial.assert_not_called()
        self.route.sendto.assert_not_called()

    def test_pair_rechecks_game_owner_between_ports(self):
        self.prepare_pair()
        self.owner.side_effect = [91, 91, 92]
        with self.assertRaises(ValueError):
            pick.paired_receive_control(*ARGS[:2], LABEL)
        self.lan.sendto.assert_called_once()
        self.route.sendto.assert_not_called()

    def test_pair_expired_observer_sends_nothing(self):
        self.prepare_pair()
        self.ready.return_value = 0
        with self.assertRaises(ValueError):
            pick.paired_receive_control(*ARGS[:2], LABEL)
        self.lan.sendto.assert_not_called()
        self.route.sendto.assert_not_called()

    def test_receive_control_rejects_another_endpoint_or_lobby(self):
        peer = ("127.0.0.1", pick.PORT)
        for reply, source in ((pick.settings_prefix(LABEL), ("127.0.0.1", 3074)),
                              (pick.settings_prefix("Kino-00112233"), peer)):
            sender = MagicMock()
            sender.__enter__.return_value = sender
            sender.getsockname.return_value = ("127.0.0.1", 51002)
            sender.recvfrom.return_value = (reply, source)
            self.sockets.side_effect = [sender]
            with patch.object(pick, "os") as platform, \
                    patch.object(pick.socket, "SO_EXCLUSIVEADDRUSE", 4, create=True), \
                    patch.object(pick, "wait_for_observer", return_value=110):
                platform.name = "nt"
                with self.assertRaises(ValueError):
                    pick.console_receive_trial(*ARGS, control_only=True)
        self.fresh.assert_not_called()

    def test_only_discovery_version_and_route_change(self):
        frame = pick.console_listing(listing(), HOST)
        self.assertEqual(len(frame), 260)
        self.assertTrue(d.valid_lan_checksum(frame))
        self.assertNotIn(b"PRIVATE", frame)
        self.assertNotIn(b"mods/", frame)
        self.assertEqual(d.describe(frame[:-2], framed=True)["missing_ps5_fields"], [])
        self.assertIn(rb"\protocol\3145", frame)
        self.assertIn(b"\\seckey\\" + INVITE + b"\\secid\\" + IDENT + b"\\", frame)
        self.assertEqual(base64.b64decode(frame[:-2].split(b"\\hostaddr\\")[1], validate=True),
                         LOCAL + UNUSED * 4 + LOCAL + b"\x01")

    def test_refuse_stale_wrong_or_malformed(self):
        for change in (dict(protocol=b"3145"), dict(hostname=b"Other"), dict(game=b""),
                       dict(clients=b"2"), dict(challenge=b"old"), dict(hw=b"garbage"),
                       dict(secid=b"F"), dict(seckey=b"x" * 32),
                       dict(hostaddr=base64.b64encode(LOCAL[:-2] + b"\x01\x01" + ROUTE[6:])),
                       dict(hostaddr=base64.b64encode(LOCAL * 3 + ROUTE[18:]))):
            with self.assertRaises(ValueError):
                pick.console_listing(listing(**change), HOST)
        for extra in (rb"\SeCiD\duplicate", b"\x00bad"):
            with self.assertRaises(ValueError):
                pick.console_listing(listing() + extra, HOST)
        with self.assertRaises(ValueError):
            pick.console_listing(listing(), GUEST)

    def test_check_does_not_open_console_socket(self):
        pick.main([*ARGS[:3], "--console-check", LABEL])
        self.sockets.assert_not_called()
        self.fresh.assert_called_once_with(*ARGS, query=d.PARTY_QUERY)
        self.assertIn("1/4", self.out.getvalue())

    def test_preview_has_no_session_fields(self):
        pick.main([*ARGS[:3], "--console-preview", LABEL])
        self.lan.sendto.assert_called_once()
        data, target = self.lan.sendto.call_args.args
        self.assertEqual(target, PEER)
        self.assertEqual(len(data), 135)
        self.assertTrue(d.valid_lan_checksum(data))
        values = d.fields(data[:-2], framed=True)
        self.assertEqual(set(values), d.PS5_FIELDS.difference(d.SESSION))
        for secret in (IDENT, INVITE, b"PRIVATE", base64.b64encode(ROUTE)):
            self.assertNotIn(secret, data)

    def test_one_reply_only_to_selected_peer_after_exact_query(self):
        self.lan.recvfrom.side_effect = [(SEARCH, (HOST, PEER[1])), (SEARCH, (GUEST, 12345)),
                                         (SEARCH[:-2] + b"ab", PEER), (d.PARTY_QUERY, PEER),
                                         (SEARCH, PEER), (SEARCH, PEER)]
        pick.main([*ARGS[:3], "--console-once", LABEL])
        self.assertEqual(self.lan.recvfrom.call_count, 5)
        self.lan.sendto.assert_called_once_with(pick.console_listing(listing(), HOST), PEER)
        self.fresh.assert_called_once_with(*ARGS, query=d.PARTY_QUERY)

    def test_no_reply_on_wrong_interface_or_profile(self):
        self.route.getsockname.return_value = (GUEST, 23456)
        with self.assertRaises(ValueError):
            pick.console_probe(*ARGS, local_only=False)
        self.checked.return_value = "Kino-00ffffff"
        with self.assertRaises(ValueError):
            pick.console_probe(*ARGS, local_only=False)
        self.lan.sendto.assert_not_called()
        self.fresh.assert_not_called()

    def test_no_unsolicited_or_late_reply(self):
        self.lan.recvfrom.side_effect = socket.timeout
        pick.console_probe(*ARGS, local_only=False)
        self.fresh.assert_not_called()
        self.lan.sendto.assert_not_called()
        self.assertIn("Aucun message du pair choisi", self.out.getvalue())

    def test_only_selected_peer_contributes_to_search_diagnostics(self):
        self.lan.recvfrom.side_effect = [
            (SEARCH, (HOST, PEER[1])), (SEARCH, (GUEST, 12345)),
            (SEARCH[:-2] + b"ab", PEER), (b"PRIVATE", PEER), socket.timeout()]
        pick.console_probe(*ARGS, local_only=False)
        self.fresh.assert_not_called()
        self.lan.sendto.assert_not_called()
        for field in ("other_source_port", "invalid_checksum", "unknown_format"):
            self.assertIn(f"'{field}': 1", self.out.getvalue())
        self.assertNotIn("valid_search", self.out.getvalue())

    def test_responding_too_late_drops_listing(self):
        self.clock.side_effect = [0, 0, 1, 1, 1 + d.WINDOW_SECONDS]
        pick.console_probe(*ARGS, local_only=False)
        self.fresh.assert_called_once_with(*ARGS, query=d.PARTY_QUERY)
        self.lan.sendto.assert_not_called()
        self.assertIn("listing_late", self.out.getvalue())

    def test_explicit_relay_verifies_endpoints_and_uses_actual_session_port(self):
        context = MagicMock()
        endpoint = context.__enter__.return_value
        endpoint.getsockname.return_value = (HOST, 52001)
        endpoint.sendto.side_effect = lambda data, peer: len(data)
        self.sockets.side_effect = [context, self.route, self.lan]
        self.route.__enter__.return_value = self.route
        self.lan.__enter__.return_value = self.lan
        client = (GUEST, 3074)
        dest = IPv4Address(HOST).packed + (52001).to_bytes(2, "little")
        probe = b"\x0d\x02\x00" + bytes(14) + IPv4Address(GUEST).packed + PORT + dest
        start = b"\x01\x02" + bytes(14)
        response = b"\x02\x02" + bytes(36)
        endpoint.recvfrom.side_effect = [(probe, (HOST, 3074)), (start, client),
                                         (probe[:-2] + PORT, client), (probe, client),
                                         (start, client), (response, (HOST, 3074))]
        with patch.object(pick.private_lobby.select, "select", side_effect=[([endpoint], [], []), ([], [], [])]):
            pick.main([*ARGS[:3], "--console-relay", LABEL])
        self.lan.sendto.assert_called_once_with(pick.console_listing(listing(), HOST, port=52001), PEER)
        self.assertEqual(endpoint.sendto.call_count, 3)
        self.assertEqual([x.args for x in endpoint.sendto.call_args_list],
                         [(b"\x0c" + probe[1:], client), (start, (HOST, 3074)), (response, client)])
        endpoint.bind.assert_called_once_with((HOST, 0))
        self.assertIn("host_replied", self.out.getvalue())

    def test_no_session_socket_advertised_on_different_address(self):
        self.lan.getsockname.return_value = (GUEST, 52001)
        with self.assertRaises(ValueError):
            pick.console_probe(*ARGS, local_only=False, endpoint=self.lan)
        self.fresh.assert_not_called()

    def test_normalized_first_field_preserves_native_and_console_destinations(self):
        body = listing()[len(d.INFO_RESPONSE) + 1:]
        first, rest = body.split(b"\\hostaddr\\")
        route, tail = rest.split(b"\\", 1)
        packet = d.INFO_RESPONSE + b"HOSTADDR\\" + route + b"\\" + first + b"\\" + tail + b"\n"
        self.assertEqual(pick.console_listing(packet, HOST), pick.console_listing(listing(), HOST))
        new = pick.lan_destination(packet, HOST)
        self.assertEqual(new, packet.replace(route, base64.b64encode(LOCAL + UNUSED * 2 + LOCAL + b"\x01")))

    def test_keep_time_for_join_inside_global_deadline(self):
        endpoint = MagicMock()
        endpoint.getsockname.return_value = (HOST, 52001)
        self.clock.side_effect = [0, 0, 108, 108, 108, 108]
        self.assertIsNone(pick.console_probe(*ARGS, local_only=False, endpoint=endpoint))
        self.lan.sendto.assert_not_called()
        self.assertIn("Trop tard", self.out.getvalue())

    def test_synthetic_search_to_host_reply_through_production_paths(self):
        # Replay an entire trial with synthetic UDP endpoints. Only sockets,
        # clocks, the profile check and the location of the game log are faked.
        client = (GUEST, 3074)
        dest = IPv4Address(HOST).packed + (52001).to_bytes(2, "little")
        probe = b"\x0d\x02\x00" + bytes(14) + IPv4Address(GUEST).packed + PORT + dest
        start = b"\x01\x02" + bytes(14)
        reply = b"\x02\x02" + bytes(36)
        with ExitStack() as stack:
            log = Path(stack.enter_context(TemporaryDirectory())) / "console.log"
            log.write_bytes(b"Accepting incoming party member\n")
            stack.enter_context(patch.object(pick.party_events, "lan_profile_log", return_value=log))
            stack.enter_context(patch.object(pick.time, "sleep"))
            select = stack.enter_context(patch.object(pick.private_lobby.select, "select"))
            session, broadcast, game = [MagicMock() for _ in range(3)]
            self.sockets.side_effect = [session, self.route, self.lan, broadcast, game]
            for sock in (session, self.route, self.lan, broadcast, game):
                sock.__enter__.return_value = sock
            session.getsockname.return_value = (HOST, 52001)
            session.sendto.side_effect = lambda data, _: len(data)
            broadcast.getsockname.return_value = (HOST, 51000)
            game.recvfrom.return_value = listing(), (HOST, pick.PORT)
            self.fresh.side_effect = FRESH
            session.recvfrom.side_effect = [(probe, client), (start, client), (reply, (HOST, 3074))]

            def verify_host(*_):
                with log.open("ab") as stream:
                    stream.write(b"Received connectReq from PRIVATE\n")
                return LABEL

            self.checked.side_effect = verify_host

            def wait_for_host(*_):
                if select.call_count > 1:
                    return [], [], []
                with log.open("ab") as stream:
                    stream.write(b"PRIVATE Received joinParty\n")
                return [session], [], []

            select.side_effect = wait_for_host
            pick.console_trial(*ARGS)
            game.sendto.assert_called_once_with(b"\xff\xff\xff\xff2getinfo xxx", (HOST, 28964))
            packet, target = self.lan.sendto.call_args.args
            self.assertEqual(target, PEER)
            self.assertEqual(len(packet), 260)
            self.assertTrue(d.valid_lan_checksum(packet))
            self.assertEqual(base64.b64decode(packet[:-2].split(b"\\hostaddr\\")[1])[:6], dest)
            self.assertEqual([x.args for x in session.sendto.call_args_list],
                             [(b"\x0c" + probe[1:], client), (start, (HOST, 3074)), (reply, client)])
            self.assertIn("join_received", self.out.getvalue())
            self.assertNotIn("member_accepted", self.out.getvalue())
            self.assertIn("peak_check_ms", self.out.getvalue())
            # Only the address check and both transfers occur after the listing.
            self.assertIn("'host_checks_ok': 3", self.out.getvalue())
            self.assertIn("'unattributed_connect_req_lines': 3", self.out.getvalue())
            self.assertNotIn("direct_received", self.out.getvalue())

    def test_loopback_only_changes_the_pc_hop(self):
        context = MagicMock()
        endpoint = context.__enter__.return_value
        endpoint.getsockname.return_value = (HOST, 52001)
        endpoint.sendto.side_effect = lambda data, peer: len(data)
        self.route.__enter__.return_value = self.route
        self.lan.__enter__.return_value = self.lan
        channel = MagicMock()
        self.sockets.side_effect = [context, self.route, self.lan, channel]
        native = channel.__enter__.return_value
        client = (GUEST, 3074)
        dest = IPv4Address(HOST).packed + (52001).to_bytes(2, "little")
        probe = b"\x0d\x02\x00" + bytes(14) + IPv4Address(GUEST).packed + PORT + dest
        start = b"\x01\x02" + bytes(14)
        endpoint.recvfrom.side_effect = [(probe, client), (start, client)]
        native.recvfrom.return_value = b"\x02\x02" + bytes(36), ("127.0.0.1", 3074)
        with patch.object(pick.private_lobby.select, "select", side_effect=[([native], [], []), ([], [], [])]):
            pick.main([*ARGS[:3], "--console-loopback", LABEL])
        self.lan.sendto.assert_called_once_with(pick.console_listing(listing(), HOST, port=52001), PEER)
        native.connect.assert_not_called()
        native.bind.assert_called_once_with(("127.0.0.1", 0))
        native.sendto.assert_called_once_with(start, ("127.0.0.1", 3074))
        endpoint.bind.assert_called_once_with((HOST, 0))
        self.assertIn("host_replied", self.out.getvalue())

    def test_switched_transport_keeps_session_opaque_and_checks_owner_on_every_transfer(self):
        client = (GUEST, 3074)
        dest = IPv4Address(HOST).packed + (52001).to_bytes(2, "little")
        probe = b"\x0d\x02\x00" + bytes(14) + IPv4Address(GUEST).packed + PORT + dest
        start = b"\x01\x02" + bytes(14)
        sender, endpoint = MagicMock(), MagicMock()
        sender.family, sender.type = socket.AF_INET, socket.SOCK_DGRAM
        sender.getsockname.return_value = ("127.0.0.1", 51002)
        sender.getpeername.side_effect = OSError("not connected")
        endpoint.getsockname.return_value = (HOST, 52001)
        endpoint.sendto.side_effect = lambda data, peer: len(data)
        endpoint.recvfrom.side_effect = [(probe, client), (start, client)]
        for sock in (sender, endpoint, self.route, self.lan):
            sock.__enter__.return_value = sock
        self.sockets.side_effect = [sender, endpoint, self.route, self.lan]
        with patch.object(pick, "os") as platform, \
                patch.object(pick.socket, "SO_EXCLUSIVEADDRUSE", 4, create=True), \
                patch.object(pick, "wait_for_observer", return_value=110), \
                patch("tools.lan_bridge.lan_menu.host_transport.TransportCheck") as guard, \
                patch.object(pick.private_lobby.select, "select", return_value=([], [], [])), \
                patch.object(pick.party_events, "begin"), patch.object(pick.party_events, "finish_console_trial"):
            platform.name = "nt"
            pick.main([*ARGS[:3], "--console-switch", LABEL])
        guard.return_value.wait.assert_called_once_with(endpoint, 95)
        self.assertEqual(guard.return_value.check.call_count, 2)
        self.assertEqual(self.checked.call_count, 2)  # initial host and discovery, before the switch
        sender.sendto.assert_called_once_with(start, ("127.0.0.1", 3074))
        endpoint.sendto.assert_called_once_with(b"\x0c" + probe[1:], client)

    def test_switched_transport_never_runs_without_the_observer(self):
        with self.assertRaisesRegex(ValueError, "témoin Windows"):
            pick.console_trial(*ARGS, loopback=True, allow_retries=True, transport=MagicMock())
        self.sockets.assert_not_called()
