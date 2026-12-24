"""Exercise the native selector with synthetic packets and no network or game files."""

from base64 import b64encode
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from ipaddress import IPv4Address
import socket
import unittest
from unittest.mock import MagicMock, call, patch

from tools.lan_bridge.lan_menu import select_host as pick


HOST = "192.168.22.23"
GUEST = "192.168.22.99"
OTHER_INTERFACE = "172.20.16.1"
PROFILE = "kino_lan_party_1234abcd"
LABEL = "Kino-1234abcd"
QUERY = pick.discovery.T5_QUERY
BODY = (rb"challenge\xxx\hostname\PRIVATE_PARTY\protocol\3141\mapname\zombie_theater"
        rb"\gametype\zom\game\mods/t5zr_party\clients\1\com_maxclients\4"
        rb"\hostaddr\PRIVATE_ENDPOINT\secid\PRIVATE_ID\seckey\PRIVATE_KEY")
FIRST = pick.discovery.INFO_RESPONSE + b"\\" + BODY + b"\n\x00"
SECOND = pick.discovery.INFO_RESPONSE + BODY
LAN_IP = IPv4Address(HOST).packed
SESSION_PORT = (3074).to_bytes(2, "little")
UNUSED = bytes((0, 255, 0, 255, 0, 0))
ROUTE = LAN_IP + SESSION_PORT + UNUSED * 2 + IPv4Address("127.0.0.1").packed + SESSION_PORT + b"\x01"


def listing(route):
    return FIRST.replace(b"PRIVATE_ENDPOINT", b64encode(route))


class NativeSelectorTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.out = StringIO()
        stack.enter_context(redirect_stdout(self.out))
        self.check = stack.enter_context(patch.object(pick, "checked_host", return_value=LABEL))
        self.route = stack.enter_context(patch.object(pick, "broadcast_source", return_value=OTHER_INTERFACE))
        self.sockets = stack.enter_context(patch.object(pick.socket, "socket"))
        stack.enter_context(patch.object(pick.time, "sleep"))
        self.contexts = [MagicMock() for _ in range(3)]
        self.sockets.side_effect = self.contexts
        self.sender, self.first, self.second = [ctx.__enter__.return_value for ctx in self.contexts]
        self.sender.send.side_effect = len
        self.sender.recv.side_effect = [QUERY, QUERY]
        self.first.recvfrom.side_effect = [(FIRST, (OTHER_INTERFACE, pick.PORT))]
        self.second.recvfrom.side_effect = [(SECOND, (HOST, pick.PORT))]

    def tearDown(self):
        self.assert_private(self.out.getvalue())

    def assert_private(self, message):
        for value in ("PRIVATE", HOST, GUEST, OTHER_INTERFACE, LABEL, PROFILE):
            self.assertNotIn(value, message)

    def publish(self, *, reply_only=False):
        pick.publish_native(PROFILE, HOST, GUEST, LABEL, reply_only=reply_only)
        self.sender.connect.assert_called_once_with((GUEST, pick.PORT))
        self.sender.bind.assert_called_once_with((HOST, pick.PREVIEW_PORT))
        self.sender.sendto.assert_not_called()

    def test_native_shape_and_optional_mod_field(self):
        for data in (FIRST, SECOND, FIRST.replace(rb"\game\mods/t5zr_party", b"")):
            self.assertIsNone(pick.check_native(data))

    def test_only_the_fourth_ipv4_changes_in_the_encoded_route(self):
        for flag in (b"\x00", b"\x01"):
            route = ROUTE[:-1] + flag
            packet = listing(route)
            expected = listing(route[:18] + LAN_IP + route[22:])
            self.assertEqual(pick.lan_destination(packet, HOST), expected)
            self.assertEqual(packet, listing(route))

    def test_reject_wrong_endpoint_unexpected_port_or_different_host(self):
        for start, replacement in (
            (0, IPv4Address(GUEST).packed), (4, b"\x0c\x02"),
            (10, SESSION_PORT), (16, SESSION_PORT),
            (18, LAN_IP), (18, IPv4Address(GUEST).packed),
            (18, bytes(4)), (22, bytes(2)),
        ):
            bad = ROUTE[:start] + replacement + ROUTE[start + len(replacement):]
            with self.subTest(offset=start), self.assertRaises(ValueError) as raised:
                pick.lan_destination(listing(bad), HOST)
            self.assert_private(str(raised.exception))
        public = "192.0.2.1"
        with self.assertRaises(ValueError):
            pick.lan_destination(listing(IPv4Address(public).packed + ROUTE[4:]), public)

    def test_bad_route_encoding_and_wrong_profile_rejected(self):
        # A noncanonical last sextet can decode to the same byte.
        bad_pad = b64encode(ROUTE)[:-3] + b"R=="
        for packet in (FIRST, listing(ROUTE[:-1]), listing(ROUTE + b"\0"),
                       FIRST.replace(b"PRIVATE_ENDPOINT", bad_pad),
                       listing(ROUTE).replace(b"zombie_theater", b"frontend"),
                       listing(ROUTE).replace(b"3141", b"3145")):
            with self.assertRaises(ValueError) as raised:
                pick.lan_destination(packet, HOST)
            self.assert_private(str(raised.exception))

    def test_lan_reply_waits_for_exact_query_and_sends_one_adjusted_listing(self):
        self.sender.recv.side_effect = [QUERY + b"\n", QUERY, QUERY]
        self.first.recvfrom.side_effect = [(listing(ROUTE), (OTHER_INTERFACE, pick.PORT))]
        pick.publish_native(PROFILE, HOST, GUEST, LABEL, reply_only=True, local_destination=True)
        self.assertEqual(self.sender.recv.call_count, 2)
        self.sender.connect.assert_called_once_with((GUEST, pick.PORT))
        self.first.sendto.assert_called_once_with(b"\xff" * 4 + b"2getinfo xxx", (HOST, pick.PORT))
        self.sender.send.assert_called_once_with(listing(ROUTE[:18] + LAN_IP + ROUTE[22:]))
        self.second.sendto.assert_not_called()
        self.assertNotIn(b64encode(ROUTE).decode(), self.out.getvalue())

    def test_lan_reply_never_replaces_invalid_route_with_a_preview(self):
        self.first.recvfrom.side_effect = [(listing(ROUTE[:-1]), (HOST, pick.PORT))]
        with self.assertRaises(ValueError):
            pick.publish_native(PROFILE, HOST, GUEST, LABEL, reply_only=True, local_destination=True)
        self.sender.send.assert_not_called()
        self.second.sendto.assert_not_called()

    def test_native_lan_reply_cli_is_silent_until_a_request_arrives(self):
        self.sender.recv.side_effect = socket.timeout()
        pick.main([PROFILE, HOST, GUEST, "--native-lan-reply", LABEL])
        self.check.assert_not_called()
        self.sender.recv.assert_called_once_with(1025)
        self.sender.send.assert_not_called()
        self.assertEqual(self.sockets.call_count, 1)

    def test_native_lan_party_cli_uses_current_route_on_both_sends(self):
        routes = [ROUTE[:-1] + flag for flag in (b"\x00", b"\x01")]
        for listener, route in zip((self.first, self.second), routes):
            listener.recvfrom.side_effect = [(listing(route), (OTHER_INTERFACE, pick.PORT))]
        pick.main([PROFILE, HOST, GUEST, "--native-lan-party", LABEL])
        self.assertEqual(self.sender.send.call_args_list,
                         [call(listing(route[:18] + LAN_IP + route[22:])) for route in routes])
        self.sender.recv.assert_called_once_with(1025)

    def test_fill_reply_uses_the_hosts_own_endpoint_only_on_request(self):
        self.first.recvfrom.side_effect = [(listing(ROUTE), (OTHER_INTERFACE, pick.PORT))]
        pick.main([PROFILE, HOST, GUEST, "--native-fill-reply", LABEL])
        self.sender.recv.assert_called_once_with(1025)
        self.sender.send.assert_called_once_with(listing(ROUTE[:6] * 4 + ROUTE[24:]))
        self.second.sendto.assert_not_called()

    def test_fill_does_not_replace_other_addresses_with_zero_port(self):
        for offset in (6, 12):
            route = ROUTE[:offset] + IPv4Address(GUEST).packed + ROUTE[offset+4:]
            with self.assertRaises(ValueError):
                pick.lan_destination(listing(route), HOST, fill_unused=True)

    def test_trial_join_is_gated_and_pinned_at_both_ends(self):
        guest, host = (GUEST, 3074), (HOST, 3074)
        browser = (GUEST, pick.PORT)
        self.sender.sendto.side_effect = lambda data, _: len(data)
        self.sender.recvfrom.side_effect = [
            (b"early", guest), (QUERY, host), (QUERY, guest), (QUERY, browser),
            (b"unsolicited", host), (QUERY, browser), (b"foreign", (OTHER_INTERFACE, 3074)),
            (b"PRIVATE", browser), (b"PRIVATE", (GUEST, 51519)),
            (b"x" * 2049, guest), (b"one", guest), (b"two", host), socket.timeout()
        ]
        self.first.recvfrom.side_effect = [(listing(ROUTE), (HOST, pick.PORT))]
        pick.main([PROFILE, HOST, GUEST, "--native-join", LABEL])
        endpoint = LAN_IP + pick.PREVIEW_PORT.to_bytes(2, "little")
        self.sender.bind.assert_called_once_with((HOST, pick.PREVIEW_PORT))
        self.assertEqual(self.sender.sendto.call_args_list, [
            call(listing(endpoint + UNUSED * 2 + endpoint + ROUTE[-1:]), browser),
            call(b"one", host), call(b"two", guest)])
        self.assertLessEqual(self.sender.settimeout.call_args.args[0], 15)
        self.assertIn("recherche=1 jeu=1 autre=1 taille=1", self.out.getvalue())
        self.assertNotIn("51519", self.out.getvalue())

    def test_trial_join_start_does_not_forward_before_browser_request(self):
        self.sender.sendto.side_effect = lambda data, _: len(data)
        self.first.recvfrom.side_effect = [(listing(ROUTE), (HOST, pick.PORT))]
        self.sender.recvfrom.side_effect = [(b"one", (GUEST, 3074)), socket.timeout()]
        pick.main([PROFILE, HOST, GUEST, "--native-join-start", LABEL])
        endpoint = LAN_IP + pick.PREVIEW_PORT.to_bytes(2, "little")
        self.sender.sendto.assert_called_once_with(listing(endpoint + UNUSED * 2 + endpoint + ROUTE[-1:]),
                                                (GUEST, pick.PORT))
        self.assertIn("Fiche = 0", self.out.getvalue())
        self.assertNotIn("Durée observée", self.out.getvalue())
        self.assertNotIn("Premier datagramme", self.out.getvalue())

    def test_trial_join_start_rechecks_host_at_refresh(self):
        self.sender.sendto.side_effect = lambda data, _: len(data)
        self.first.recvfrom.side_effect = [(listing(ROUTE), (HOST, pick.PORT))]
        self.check.side_effect = [LABEL, "Kino-ffffffff"]
        self.sender.recvfrom.side_effect = [(QUERY, (GUEST, pick.PORT)), (b"one", (GUEST, 3074))]
        with self.assertRaises(ValueError):
            pick.trial_join(PROFILE, HOST, GUEST, LABEL, seed=True)
        self.assertEqual(self.sender.sendto.call_count, 1)
        self.assertEqual(self.sender.recvfrom.call_count, 1)

    def test_trial_join_checks_deadline_after_receive(self):
        self.sender.sendto.side_effect = lambda data, _: len(data)
        self.first.recvfrom.side_effect = [(listing(ROUTE), (HOST, pick.PORT))]
        now = [0]
        def receive(_):
            if now[0] == 0:
                now[0] = 100
                return QUERY, (GUEST, pick.PORT)
            now[0] += 15
            return b"data", (GUEST, 3074)
        self.sender.recvfrom.side_effect = receive
        with patch.object(pick.time, "monotonic", side_effect=lambda: now[0]):
            pick.trial_join(PROFILE, HOST, GUEST, LABEL)
        self.assertEqual(self.sender.sendto.call_count, 2)
        self.assertEqual(self.sender.settimeout.call_args.args[0], 5)
        # R arrives at t=100. The first session packet arrives at t=115.
        # Only five seconds remain on that receive, but the observation started at R.
        self.assertIn("Durée observée après la réponse à R = 20.0 s", self.out.getvalue())

    def test_trial_join_limits_each_direction_independently(self):
        self.sender.sendto.side_effect = lambda data, _: len(data)
        self.sender.recvfrom.side_effect = ([(QUERY, (GUEST, pick.PORT))] +
                                            [(b"a", (GUEST, 3074))] * 19 + [(b"b", (HOST, 3074))] * 16)
        self.first.recvfrom.side_effect = [(listing(ROUTE), (HOST, pick.PORT))]
        pick.trial_join(PROFILE, HOST, GUEST, LABEL)
        self.assertEqual(self.sender.sendto.call_args_list[1:],
                         [call(b"a", (HOST, 3074))] * 12 + [call(b"b", (GUEST, 3074))] * 12)

    def test_bad_profiles_or_incomplete_listings_are_never_printed(self):
        for packet in (
            FIRST[1:], FIRST + b"A" * 1024, FIRST + rb"\clients\1",
            FIRST.replace(b"3141", b"3145"), FIRST.replace(b"zombie_theater", b"frontend"),
            FIRST.replace(rb"gametype\zom", rb"gametype\cmp"), FIRST.replace(b"mods/t5zr_party", b"mods/other"),
            FIRST.replace(rb"clients\1", rb"clients\0"), FIRST.replace(rb"clients\4", rb"clients\8"),
            FIRST.replace(rb"\hostaddr\PRIVATE_ENDPOINT", b""),
            FIRST.replace(rb"\secid\PRIVATE_ID", b""), FIRST.replace(b"PRIVATE_KEY", b""),
        ):
            with self.assertRaises(ValueError) as raised:
                pick.check_native(packet)
            self.assert_private(str(raised.exception))

    def test_one_initial_listing_and_one_fresh_reply_unchanged(self):
        self.publish()
        self.assertEqual(self.check.call_args_list, [call(PROFILE, HOST, GUEST)] * 2)
        self.assertEqual(self.sender.send.call_args_list, [call(FIRST), call(SECOND)])
        self.sender.recv.assert_called_once_with(1025)
        for listener in (self.first, self.second):
            listener.sendto.assert_called_once_with(b"\xff" * 4 + b"2getinfo xxx", (HOST, pick.PORT))

    def test_reply_only_requires_an_exact_query_and_ignores_foreign_sources(self):
        self.sender.recv.side_effect = [b"other", QUERY + b"\n", QUERY, QUERY]
        self.first.recvfrom.side_effect = [
            (SECOND, (GUEST, pick.PORT)), (SECOND, (HOST, pick.PORT + 1)),
            (FIRST, (HOST, pick.PORT))]
        self.publish(reply_only=True)
        self.assertEqual(self.sender.recv.call_count, 3)
        self.assertEqual(self.first.recvfrom.call_count, 3)
        self.sender.send.assert_called_once_with(FIRST)
        self.check.assert_called_once_with(PROFILE, HOST, GUEST)
        self.second.sendto.assert_not_called()

    def test_no_query_means_no_host_check_or_publication_in_reply_only_mode(self):
        self.sender.recv.side_effect = socket.timeout()
        self.publish(reply_only=True)
        self.sender.send.assert_not_called()
        self.route.assert_not_called()
        self.check.assert_not_called()
        self.assertLessEqual(self.sender.settimeout.call_args.args[0], 120)

    def test_new_host_before_refresh_stops_second_publication(self):
        self.check.side_effect = [LABEL, "Kino-ffffffff"]
        with self.assertRaises(ValueError) as raised:
            self.publish()
        self.assert_private(str(raised.exception))
        self.sender.send.assert_called_once_with(FIRST)
        self.second.sendto.assert_not_called()

    def test_changed_profile_and_missing_response_never_fall_back_to_preview(self):
        for reply in ([socket.timeout()], [(FIRST.replace(b"3141", b"3145"), (HOST, pick.PORT))]):
            self.sockets.side_effect = self.contexts
            self.first.recvfrom.side_effect = reply
            with self.assertRaises(ValueError) as raised:
                self.publish()
            self.assert_private(str(raised.exception))
            self.sender.send.assert_not_called()

    def test_refuse_guest_outside_lan_and_report_incomplete_send(self):
        with self.assertRaises(ValueError):
            pick.publish_native(PROFILE, HOST, "192.168.23.1", LABEL)
        self.sockets.assert_not_called()
        self.sender.send.side_effect = None
        self.sender.send.return_value = len(FIRST) - 1
        with self.assertRaises(OSError) as raised:
            self.publish()
        self.assert_private(str(raised.exception))
        self.sender.recv.assert_not_called()
