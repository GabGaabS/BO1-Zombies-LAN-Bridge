"""Synthetic T5 hosts, with real UDP confined to ephemeral loopback sockets."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from tools.lan_bridge import connected_pc as pc, discovery, party_events


HOST, GUEST = "192.168.22.23", "192.168.22.24"
STATE = HOST, 24, 2, 98, 1024
PEER = GUEST, 28964
LAN = (b'"onlinegame" is: "0" default: "0"\n'
       b'"systemlink" is: "1" default: "0"\n'
       b'"com_useRawUDP" is: "1" default: "0"\n')
REQUEST = b"Request for 1 players to join the party PRIVATE\n"
ACCEPT = b"Accepting incoming party member PRIVATE\n"
REJECT = b"Rejecting incoming party member PRIVATE\n"


def readback(players):
    return (b'"party_playerCount" is: "%d^7" default: "0^7"\n' % players
            + b'"party_host" is: "1^7" default: "0^7"\n')


def restored(players):
    return (b'"com_useRawUDP" is: "0" default: "0"\n'
            b'"onlinegame" is: "1" default: "0"\n'
            b'"systemlink" is: "0" default: "0"\n' + readback(players))


def packet(players):
    route = socket.inet_aton(HOST) + b"\x02\x0c" + bytes(12) + bytes.fromhex("cb00712a 49bc 01")
    return (discovery.INFO_RESPONSE + rb"\hostname\PRIVATE\game\\protocol\3141\challenge\xxx\clients"
            + b"\\%d" % players + rb"\com_maxclients\4\gametype\zom\mapname\zombie_theater\hw\1"
            rb"\secid\0011223344556677\seckey\0123456789abcdef0123456789abcdef\hostaddr"
            + b"\\" + base64.b64encode(route) + b"\n\0")


class NativeControlTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.stdout = stack.enter_context(redirect_stdout(StringIO()))
        self.errors = stack.enter_context(redirect_stderr(StringIO()))
        self.path = Path(stack.enter_context(tempfile.TemporaryDirectory()), "console.log")
        self.path.write_bytes(REQUEST + ACCEPT + readback(3))
        self.start = party_events.begin(self.path)
        self.append(restored(1))
        stack.enter_context(patch.object(pc.listing, "log_path", return_value=self.path))
        stack.enter_context(patch.object(socket, "SO_EXCLUSIVEADDRUSE", 4, create=True))
        self.owner = stack.enter_context(patch.object(pc.host_transport, "local_owner", return_value=98))
        self.snap = stack.enter_context(patch.object(pc.listing, "snapshot", return_value=STATE))

    def append(self, data):
        with self.path.open("ab") as out:
            out.write(data)

    def tearDown(self):
        for private in (HOST, GUEST, "PRIVATE", "00112233", "0123456789", "203.0.113"):
            self.assertNotIn(private, self.stdout.getvalue() + self.errors.getvalue())

    def trial(self, *, native=None, state=STATE, guest=GUEST, age=0, players=1, seed=True):
        return pc.trial(packet(players) if native is None else native, state, self.start,
                        time.monotonic() - age, guest, players, seed=seed)

    def sockets(self, mock):
        route, browser = MagicMock(), MagicMock()
        mock.side_effect = [route, browser]
        route = route.__enter__.return_value
        route.getsockname.return_value = (HOST, 50041)
        browser = browser.__enter__.return_value
        browser.sendto.side_effect = lambda data, peer: len(data)
        return browser

    def test_end_to_end_trigger_restore_publish_readback_both_counts(self):
        for initial in (1, 2):
            with self.subTest(initial=initial), patch.object(socket, "socket") as sockets:
                guard, listener, route = MagicMock(), MagicMock(), MagicMock()
                browser = self.sockets(sockets)
                sockets.side_effect = [guard, listener, route, *sockets.side_effect]
                route.__enter__.return_value.getsockname.return_value = (HOST, 55001)
                local = listener.__enter__.return_value
                local.recvfrom.return_value = packet(initial), (HOST, 28960)

                def query(data, peer):
                    self.assertEqual((data, peer), (discovery.PARTY_QUERY, (HOST, 28960)))
                    self.append(restored(initial))
                    return len(data)

                def update(_):
                    self.append(REQUEST + ACCEPT + readback(initial + 1) if browser.close.called else LAN)

                local.sendto.side_effect = query
                browser.recvfrom.side_effect = [(discovery.T5_QUERY, PEER), (discovery.T5_QUERY, PEER)]
                with patch.object(time, "sleep", side_effect=update):
                    code = pc.main(["--confirm-connected-kino", "--guest", GUEST, "--players", str(initial)])
                self.assertEqual(code, 0)
                data = json.loads(next(l for l in reversed(self.stdout.getvalue().splitlines()) if l.startswith("{")))
                self.assertEqual(data["pc_discovery"]["reply"]["protocol"], 3141)
                self.assertEqual(data["trial"]["stage"], "host_admission_observed")
                self.assertEqual(data["trial"]["post_listing_count"], initial + 1)
                self.assertEqual(data["trial"]["browser_query"]["command"], "getinfo xxx")
                self.assertEqual(browser.recvfrom.call_count, 1)
                browser.bind.assert_called_once_with((HOST, 28965))
                self.assertEqual([call.args for call in browser.sendto.call_args_list], [(packet(initial), PEER)] * 2)
                self.assertEqual(sockets.call_count, 5)
                guard.__enter__.return_value.sendto.assert_not_called()

    @patch.object(socket, "socket")
    def test_one_refresh_only_for_selected_pc(self, sockets):
        browser = self.sockets(sockets)
        browser.recvfrom.side_effect = [(discovery.T5_QUERY, (GUEST, 3074)), (discovery.T5_QUERY, (HOST, 28964)),
                                        (discovery.PARTY_QUERY, PEER), (discovery.T5_QUERY + b"\0", PEER),
                                        (discovery.T5_QUERY, PEER)]
        with patch.object(pc, "OBSERVE_SECONDS", 0):
            report = self.trial(seed=False)
        self.assertFalse(report["initial_sent"])
        self.assertEqual(report["stage"], "no_join_marker")
        self.assertIsNone(report["post_listing_count"])
        browser.sendto.assert_called_once_with(packet(1), PEER)

    @patch.object(socket, "socket")
    def test_no_refresh_cannot_report_success(self, sockets):
        browser = self.sockets(sockets)
        browser.recvfrom.side_effect = socket.timeout
        with patch.object(pc, "observe") as observe:
            report = self.trial()
            self.assertEqual(report, {"initial_sent": True, "refresh_sent": False, "stage": "no_fresh_search"})
            observe.assert_not_called()
        browser.sendto.assert_called_once_with(packet(1), PEER)

    @patch.object(socket, "socket")
    def test_no_announcement_without_correct_checked_route_and_profile(self, sockets):
        for options in (dict(guest=HOST), dict(guest="192.168.23.1"), dict(guest="192.168.22.255"),
                        dict(state=(HOST, 25, *STATE[2:])), dict(players=3), dict(players=True),
                        dict(native=packet(2)), dict(native=packet(1).replace(b"3141", b"3145")),
                        dict(native=packet(1).replace(b"zombie_theater", b"other")),
                        dict(native=packet(1).replace(b"game\\\\", b"game\\mod\\")),
                        dict(native=packet(1).replace(b"0011223344556677", b"")),
                        dict(native=packet(1)[:-12]), dict(native=packet(1)[:-2] + rb"\clients\1")):
            with self.assertRaises(ValueError):
                self.trial(**options)
        sockets.assert_not_called()

    def test_expired_or_changed_before_initial_publication(self):
        for event in (b"Invite success\n", ACCEPT, REQUEST, b"Calling Party_StopParty\n",
                      b'"party_host" is: "0" default: "0"\n', readback(2), b"partial"):
            with self.subTest(event=event), patch.object(socket, "socket") as sockets:
                self.path.write_bytes(b"x" * self.start.offset + restored(1) + event)
                browser = self.sockets(sockets)
                with self.assertRaises(ValueError):
                    self.trial()
                browser.sendto.assert_not_called()
        self.path.write_bytes(b"x" * self.start.offset + restored(1))
        with patch.object(socket, "socket") as sockets:
            browser = self.sockets(sockets)
            with self.assertRaises(ValueError):
                self.trial(age=pc.SEARCH_SECONDS + 1)
            browser.sendto.assert_not_called()

    @patch.object(socket, "socket")
    def test_missing_log_during_final_validation(self, sockets):
        browser = self.sockets(sockets)
        with patch.object(party_events, "finish", return_value={"coverage": "log_changed"}):
            with self.assertRaises(ValueError):
                self.trial()
        browser.sendto.assert_not_called()

    def test_revalidate_owner_and_room_before_refresh(self):
        for event in (ACCEPT, b"Invite success\n", readback(2), b"CL_Disconnect\n", None):
            with self.subTest(event=event), patch.object(socket, "socket") as sockets:
                browser = self.sockets(sockets)
                def receive(_):
                    if event is None:
                        self.owner.return_value = 10
                    else:
                        self.append(event)
                    return discovery.T5_QUERY, PEER
                self.path.write_bytes(b"x" * self.start.offset + restored(1))
                browser.recvfrom.side_effect = receive
                with self.assertRaises(ValueError):
                    self.trial()
                browser.sendto.assert_called_once_with(packet(1), PEER)

    @patch.object(socket, "socket")
    def test_invalid_args_before_lan_query(self, sockets):
        for args in ([], ["--players", "1", "--guest", GUEST],
                     ["--confirm-connected-kino", "--guest", GUEST, "--players", "3"],
                     ["--confirm-connected-kino", "--guest", HOST, "--players", "2"],
                     ["--confirm-connected-kino", "--guest", "192.168.23.1", "--players", "1"]):
            with self.assertRaises(SystemExit):
                pc.main(args)
        with self.assertRaises(ValueError):
            pc.listing.probe(on_lan_window=True, players=1, verified_party=MagicMock())
        sockets.assert_not_called()

    def test_guided_mode_requires_confirmation_and_an_explicit_guest(self):
        with patch.object(pc.listing, "probe", return_value={"result": "timeout"}) as probe:
            for entries in ([""], ["1", ""], ["2", GUEST, "n"]):
                with patch("builtins.input", side_effect=entries):
                    self.assertEqual(pc.main(["--guided"]), 1)
            probe.assert_not_called()
            with self.assertRaises(SystemExit):
                pc.main(["--guided", "--guest", GUEST])
            with patch("builtins.input", side_effect=["1", GUEST, "o"]):
                self.assertEqual(pc.main(["--guided"]), 1)
            self.assertEqual(probe.call_args.kwargs["pc_guest"], GUEST)
            self.assertEqual(probe.call_args.kwargs["players"], 1)
            self.assertIn(pc.SWITCH, self.stdout.getvalue())

    def test_observation_does_not_conflate_invites_counts_and_admissions(self):
        data = REQUEST + ACCEPT + readback(2)
        for text, expected in ((data, "host_admission_observed"), (ACCEPT + readback(2), "admission_unconfirmed"),
                               (readback(2) + REQUEST + ACCEPT, "admission_unconfirmed"),
                               (REQUEST + ACCEPT, "admission_unconfirmed"), (REQUEST, "request_observed"),
                               (b"Invite success\n" + data, "ambiguous"), (REQUEST + REJECT, "host_rejected"),
                               (REQUEST + b"chat: " + ACCEPT + readback(2), "count_only"),
                               (REQUEST + data, "ambiguous"), (data + REJECT, "ambiguous"),
                               (b"fs_game mismatch\n" + data, "ambiguous"), (b"", "no_join_marker")):
            with self.subTest(expected=expected):
                self.assertEqual(pc.observation(text, 1)["stage"], expected)
        for text in (readback(3), readback(2) + readback(1), data + b"Party_StopParty\n"):
            with self.assertRaises(ValueError):
                pc.observation(text, 1)

    def test_udp_loopback_only_unchanged_datagrams(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as browser, ThreadPoolExecutor(1) as pool:
            for sock in (sender, browser):
                sock.bind(("127.0.0.1", 0))
            browser.settimeout(2)
            source = sender.getsockname()

            def refresh():
                self.assertEqual(browser.recvfrom(1025), (packet(1), source))
                browser.sendto(discovery.T5_QUERY, source)
                self.assertEqual(browser.recvfrom(1025), (packet(1), source))
                self.append(REQUEST + ACCEPT + readback(2))

            actual = pool.submit(refresh)
            with patch.object(pc, "SEARCH_SECONDS", 3), patch.object(pc, "OBSERVE_SECONDS", 3):
                result = pc.publish(sender, browser.getsockname(), packet(1), STATE, self.start,
                                    time.monotonic(), 1, seed=True)
            actual.result(timeout=3)
            self.assertTrue(result["refresh_sent"])
            self.assertEqual(result["stage"], "host_admission_observed")
