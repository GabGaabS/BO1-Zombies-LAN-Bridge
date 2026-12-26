import contextlib
import io
import json
import socket
import unittest
from unittest.mock import MagicMock, patch

from tools.lan_bridge import analyze, compat, kino


DEVICE = compat.lan_interface("192.168.10.4/24")
PEER = (str(DEVICE.ip), 17476)
SEARCH = analyze.FRAMED_GETINFO_PREFIX + b"\x00\x01"
REPLY = (analyze.INFO_RESPONSE + b"hostname\\T5ZR-local-test\\mapname\\zombie_theater"
         b"\\gametype\\zom\\game\\\\pswrd\\0\\clients\\0\\com_maxclients\\4\\voice\\1\\pure\\0")


class KinoTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.socket = stack.enter_context(patch("socket.socket"))
        self.route, self.lan = MagicMock(), MagicMock()
        self.route.getsockname.return_value = ("192.168.10.5", 54560)
        self.route.__enter__.return_value = self.route
        self.lan.__enter__.return_value = self.lan
        self.socket.side_effect = [self.route, self.lan]
        stack.enter_context(contextlib.redirect_stderr(io.StringIO()))

    def test_ps5_protocol_is_passive_and_identifiers_stay_private(self):
        data = (analyze.FRAMED_INFO_RESPONSE + b"challenge\\xxx\\protocol\\3145"
                b"\\hostname\\PRIVATE_NAME\\secid\\PRIVATE_SESSION")
        info = analyze.inspect_payload(data)
        self.assertEqual(info["framed_command"], "inforesponse")
        self.assertEqual(info["protocol_fields"], ["3145"])
        self.assertNotIn("command", info)
        self.assertNotIn("PRIVATE", json.dumps(info))
        self.assertNotIn("framed_command", analyze.inspect_payload(b"\x00\x04" + data[2:]))

    def test_default_only_asks_local_server(self):
        self.route.recv.return_value = REPLY
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(kino.main([]), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["t5_reply_bytes"], 133)
        self.assertIsNone(result["same_protocol_number"])
        self.assertNotIn("trial", result)
        self.route.connect.assert_called_once_with(("127.0.0.1", 28963))
        self.route.send.assert_called_once_with(b"\xff" * 4 + b"getinfo xxx")
        self.assertEqual(self.socket.call_count, 1)

    def test_comparison_uses_log_and_omits_all_values_except_protocol_and_counts(self):
        log = MagicMock()
        log.open.return_value.__enter__.return_value = [b' protocol "3141"\n']
        result = kino.compare(REPLY + b"\\secid\\PRIVATE", kino.log_protocol(log))
        self.assertFalse(result["same_protocol_number"])
        self.assertIn("protocol", result["ps5_fields_missing_in_t5"])
        self.assertNotIn("secid", result["ps5_fields_missing_in_t5"])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertFalse(kino.compare(REPLY, 3145)["compatibility_established"])

    def test_no_lan_without_both_flags(self):
        for args in (["--send-once"], ["--observe-followup"], ["--ps5", str(DEVICE)],
                     ["--send-once", "--ps5", "8.8.8.8/24"]):
            with self.assertRaises(SystemExit):
                kino.main(args)
        self.socket.assert_not_called()

    def test_public_listing_preserves_the_host_protocol_and_omits_session_data(self):
        listing = kino.public_listing(REPLY, 3141)
        self.assertEqual(listing, b"\x04\x00" + b"\xff" * 4 + b"infoResponse\n"
                         b"\\challenge\\xxx\\protocol\\3141\\hostname\\T5ZR-local-test"
                         b"\\mapname\\zombie_theater\\clients\\0\\com_maxclients\\4\\gametype\\zom")
        self.assertEqual(analyze.inspect_payload(listing)["protocol_fields"], ["3141"])
        for invalid in (None, 0, True, "3145", -1):
            with self.assertRaises(ValueError):
                kino.public_listing(REPLY, invalid)

    def test_one_new_query_one_real_response(self):
        self.lan.recvfrom.side_effect = [(SEARCH, ("192.168.10.9", 17476)),
                                         (SEARCH, (PEER[0], 17477)), (SEARCH, PEER), (SEARCH, PEER)]
        with patch.object(kino, "fetch", return_value=REPLY) as fetch:
            self.assertEqual(kino.send_once(DEVICE, REPLY, 3141)["sent"], 1)
        fetch.assert_called_once_with(b"\xff" * 4 + b"getinfo xxx")
        self.lan.sendto.assert_called_once_with(kino.public_listing(REPLY, 3141), PEER)
        self.assertEqual(self.lan.recvfrom.call_count, 3)

    def test_followup_is_passive_limited_to_selected_console_and_does_not_log_values(self):
        direct = b"\xff" * 4
        self.lan.recvfrom.side_effect = [(SEARCH, PEER), (SEARCH, ("192.168.10.9", 17476)),
                                         (SEARCH, (PEER[0], 17477)), (SEARCH, PEER),
                                         (direct + b"connectReq", PEER), (direct + b"disconnect", PEER),
                                         (direct + b"connectReq PRIVATE", PEER), socket.timeout()]
        with patch.object(kino, "fetch", return_value=REPLY) as fetch:
            trial = kino.send_once(DEVICE, REPLY, 3141, followup=True)
        self.assertEqual(trial["followup"], {"stop_reason": "duration", "counts": {
            "repeat_search": 1, "direct_connect_request": 1, "direct_disconnect": 1, "other": 1}})
        self.assertNotIn("PRIVATE", json.dumps(trial))
        fetch.assert_called_once()
        self.lan.sendto.assert_called_once_with(kino.public_listing(REPLY, 3141), PEER)

    def test_followup_caps_even_unrelated_traffic_and_excludes_late_packets(self):
        self.lan.recvfrom.return_value = (SEARCH, ("192.168.10.9", 17476))
        self.assertEqual(kino.observe_followup(self.lan, PEER), {"counts": {}, "stop_reason": "packet_limit"})
        self.assertEqual(self.lan.recvfrom.call_count, 32)
        self.lan.recvfrom.return_value = (SEARCH, PEER)
        with patch.object(kino.time, "monotonic", side_effect=[0, 0, 2]):
            self.assertEqual(kino.observe_followup(self.lan, PEER), {"counts": {}, "stop_reason": "duration"})
        self.lan.recvfrom.side_effect = OSError()
        self.assertEqual(kino.observe_followup(self.lan, PEER)["stop_reason"], "network_error")
        self.lan.sendto.assert_not_called()

    def test_stale_query_and_slow_or_missing_upstream_never_send(self):
        self.lan.recvfrom.return_value = (SEARCH, PEER)
        self.socket.side_effect = [self.route, self.lan] * 3
        with patch.object(kino.time, "monotonic", side_effect=[0, 0, 60]), patch.object(kino, "fetch") as fetch:
            self.assertEqual(kino.send_once(DEVICE, REPLY, 3141)["stage"], "expired_query")
            fetch.assert_not_called()
        with patch.object(kino.time, "monotonic", side_effect=[0, 0, 1, 3]), \
                patch.object(kino, "fetch", return_value=REPLY):
            self.assertEqual(kino.send_once(DEVICE, REPLY, 3141)["stage"], "expired_query")
        with patch.object(kino, "fetch", side_effect=socket.timeout()):
            self.assertEqual(kino.send_once(DEVICE, REPLY, 3141)["stage"], "upstream_timeout")
        self.lan.sendto.assert_not_called()

    def test_listing_uses_real_occupancy_and_aborts_if_it_changes(self):
        occupied = REPLY.replace(b"clients\\0", b"clients\\1")
        listing = kino.public_listing(occupied, 3141)
        self.assertIn(b"\\clients\\1\\com_maxclients\\4", listing)
        self.assertEqual(len(listing), 135)
        with self.assertRaises(ValueError):
            kino.public_listing(occupied.replace(b"clients\\1", b"clients\\2"), 3141)
        self.lan.recvfrom.return_value = (SEARCH, PEER)
        with patch.object(kino, "fetch", return_value=REPLY):
            self.assertEqual(kino.send_once(DEVICE, occupied, 3141)["stage"], "server_changed")
        self.lan.sendto.assert_not_called()

    def test_unexpected_or_changed_reply_never_reaches_console(self):
        for data in (REPLY + b"\\unlisted\\data", REPLY + b"\\voice\\1",
                     REPLY.replace(b"zombie_theater", b"zombie_other"), REPLY[:-1], b""):
            with self.assertRaises(ValueError):
                kino.send_once(DEVICE, data, 3141)
        self.socket.assert_not_called()
        self.lan.recvfrom.return_value = (SEARCH, PEER)
        with patch.object(kino, "fetch", return_value=REPLY + b"\\unlisted\\data"):
            self.assertEqual(kino.send_once(DEVICE, REPLY, 3141)["stage"], "server_changed")
        self.lan.sendto.assert_not_called()

    def test_bad_query_or_timeout_never_sends(self):
        self.lan.recvfrom.side_effect = [(SEARCH[:-1], PEER), socket.timeout()]
        self.socket.side_effect = [self.route, self.lan] * 2
        self.assertEqual(kino.send_once(DEVICE, REPLY, 3141)["stage"], "unexpected_query")
        self.assertEqual(kino.send_once(DEVICE, REPLY, 3141)["stage"], "no_query")
        self.lan.sendto.assert_not_called()

    def test_wrong_subnet_refused(self):
        self.route.getsockname.return_value = ("192.168.99.5", 54560)
        with self.assertRaises(ValueError):
            kino.send_once(DEVICE, REPLY, 3141)
        self.lan.bind.assert_not_called()

    def test_wait_for_real_pc_and_stop_if_absent(self):
        occupied = REPLY.replace(b"clients\\0", b"clients\\1")
        with patch.object(kino.time, "sleep"), patch.object(kino, "fetch", return_value=occupied):
            self.assertEqual(kino.wait_for_player(REPLY), occupied)
        with patch.object(kino.time, "monotonic", side_effect=[0, 91]):
            with self.assertRaises(TimeoutError):
                kino.wait_for_player(REPLY)
        self.socket.assert_not_called()
