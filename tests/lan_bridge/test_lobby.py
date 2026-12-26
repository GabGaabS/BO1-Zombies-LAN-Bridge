"""Kino session routing with synthetic public fields and in-memory sockets."""

import contextlib
import io
import json
import socket
import unittest
from unittest.mock import MagicMock, call, patch

from tools.lan_bridge import compat, discovery, kino, lobby


DEVICE = compat.lan_interface("192.168.10.2/24")
PEER = (str(DEVICE.ip), 17476)
SEARCH = discovery.FRAMED_GETINFO_PREFIX + b"??"
EMPTY = discovery.INFO_RESPONSE + b"\\".join(v for pair in kino.PUBLIC_KINO.items() for v in pair)
HOST = EMPTY.replace(b"clients\\0", b"clients\\1")
LISTING = kino.public_listing(HOST, 3141)
REQUEST = b"\xff" * 4 + b"connectReq"
SETTINGS = b"\xff" * 4 + b'connectRes "zombie_theater" "zom" "PRIVATE"'


class LobbyTests(unittest.TestCase):
    def setUp(self):
        resources = contextlib.ExitStack()
        self.addCleanup(resources.close)
        self.sockets = resources.enter_context(patch("socket.socket", side_effect=AssertionError("network")))
        resources.enter_context(contextlib.redirect_stderr(io.StringIO()))
        self.lan = lobby.Window(0, HOST, LISTING)
        self.local = lobby.Window(0, EMPTY, None)

    def advertise(self):
        self.assertEqual(self.lan.receive(0, "client", SEARCH), ("server", discovery.T5_QUERY))
        self.assertEqual(self.lan.receive(0.1, "server", HOST), ("client", LISTING))

    def test_select_after_previous_two_second_limit_and_forward_settings(self):
        self.advertise()
        self.assertEqual(self.lan.receive(15, "client", REQUEST), ("server", discovery.T5_QUERY))
        self.assertEqual(self.lan.receive(15.1, "server", HOST), ("server", REQUEST))
        self.assertIsNone(self.lan.receive(15.2, "client", b"PRIVATE"))
        self.assertEqual(self.lan.receive(15.3, "server", SETTINGS), ("client", SETTINGS))
        self.assertEqual(self.lan.receive(16, "client", b"\x00\x01PRIVATE"), ("server", b"\x00\x01PRIVATE"))
        self.assertEqual(self.lan.receive(17, "server", b"\x80PRIVATE"), ("client", b"\x80PRIVATE"))
        self.assertIsNone(self.lan.receive(18, "client", SEARCH))
        self.assertEqual(self.lan.receive(19, "client", lobby.DISCONNECT), ("server", lobby.DISCONNECT))
        self.assertIsNone(self.lan.receive(19.1, "server", SETTINGS))
        result = self.lan.report()
        self.assertEqual(result["settings_shape"], "kino_zombies")
        self.assertEqual(result["stop_reason"], "disconnect")
        self.assertFalse(result["compatibility_established"])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_window_rechecks_host_before_each_refresh(self):
        self.advertise()
        self.assertIsNone(self.lan.receive(0.2, "client", SEARCH))
        self.assertEqual(self.lan.receive(10, "client", SEARCH), ("server", discovery.T5_QUERY))
        self.assertEqual(self.lan.receive(10.2, "server", HOST), ("client", LISTING))
        self.assertEqual(self.lan.report()["counts"]["listings"], 2)
        self.assertEqual(self.lan.receive(35, "client", REQUEST), ("server", discovery.T5_QUERY))
        self.assertIsNone(self.lan.receive(35.2, "server", EMPTY))
        self.assertEqual(self.lan.stop, "host_changed")

    def test_no_recent_advertisement_no_lan_join(self):
        self.assertIsNone(self.lan.receive(0, "client", REQUEST))
        self.advertise()
        self.assertIsNone(self.lan.receive(31, "client", REQUEST))
        self.assertEqual(self.lan.counts["request_without_recent_listing"], 2)
        self.assertEqual(self.lan.phase, "waiting")

    def test_select_during_refresh_only_after_a_previous_listing(self):
        self.lan.receive(0, "client", SEARCH)
        self.assertIsNone(self.lan.receive(0.1, "client", REQUEST))
        self.assertEqual(self.lan.receive(0.2, "server", HOST), ("client", LISTING))
        self.assertEqual(self.lan.receive(3, "client", SEARCH), ("server", discovery.T5_QUERY))
        self.assertIsNone(self.lan.receive(3.1, "client", REQUEST))
        self.assertEqual(self.lan.receive(3.2, "server", HOST), ("server", REQUEST))
        self.assertEqual(self.lan.counts["direct_requests"], 1)
        self.assertEqual(self.lan.receive(3.3, "server", SETTINGS), ("client", SETTINGS))

    def test_unclassified_or_conflicting_settings_cannot_open_transport(self):
        for reply, reason in ((lobby.RESPONSE + b" PRIVATE", "unverified_settings"),
                              (SETTINGS.replace(b"zom\"", b"dm\""), "settings_mismatch"),
                              (SETTINGS.replace(b"theater", b"other"), "settings_mismatch")):
            w = lobby.Window(0, EMPTY, None)
            w.receive(0, "client", REQUEST)
            w.receive(0.1, "server", EMPTY)
            self.assertIsNone(w.receive(0.2, "server", reply))
            self.assertEqual(w.stop, reason)
            self.assertEqual(w.report()["settings_bytes"], len(reply))
            self.assertNotIn("PRIVATE", json.dumps(w.report()))
            self.assertIsNone(w.receive(0.3, "client", b"later"))

    def test_zombies_menu_is_not_a_loaded_kino_host(self):
        response = lobby.RESPONSE + b' "" "PRIVATE" "frontend" "zom" ' + bytes(25)
        self.assertEqual(lobby.settings_shape(response), "frontend_zombies")
        for malformed in (response.replace(b'"zom"', b'"zombie"'), response.replace(b'""', b'"x"'),
                          response.replace(b"PRIVATE", b"PRIV\x00ATE")):
            self.assertNotEqual(lobby.settings_shape(malformed), "frontend_zombies")
        self.local.receive(0, "client", REQUEST)
        self.local.receive(0.1, "server", EMPTY)
        self.assertIsNone(self.local.receive(0.2, "server", response))
        self.assertEqual(self.local.stop, "unverified_settings")
        self.assertNotIn("PRIVATE", json.dumps(self.local.report()))

    def test_no_unsolicited_or_guessed_messages(self):
        for data in (b"", SETTINGS, lobby.RESPONSE, REQUEST + b" PRIVATE", SEARCH[:-1],
                     b"\x00\x04" + REQUEST + b"??", b"\x00\x04" + discovery.OOB + b"2connectReq??"):
            self.assertIsNone(self.lan.receive(0, "client", data))
        self.assertIsNone(self.lan.receive(0, "server", SETTINGS))
        self.assertEqual(self.lan.phase, "waiting")
        self.assertEqual(self.lan.counts["unknown_framed_messages"], 3)
        self.assertIsNone(self.local.receive(0, "client", SEARCH))
        self.assertIsNone(self.local.receive(0, "client", b"PRIVATE"))

    def test_local_control_requires_exact_request_and_a_fresh_empty_host(self):
        self.assertEqual(self.local.receive(1, "client", REQUEST), ("server", discovery.T5_QUERY))
        self.assertEqual(self.local.receive(1.1, "server", EMPTY), ("server", REQUEST))
        self.assertEqual(self.local.receive(1.2, "server", SETTINGS), ("client", SETTINGS))
        self.assertEqual(self.local.report()["mode"], "local_control")
        self.assertEqual(self.local.report()["counts"].get("listings", 0), 0)

    def test_reject_wrong_reply_name_empty_reply_or_oversized_data(self):
        self.local.receive(0, "client", REQUEST)
        self.local.receive(0, "server", EMPTY)
        for data in (lobby.RESPONSE, lobby.RESPONSE + b" ", lobby.RESPONSE + b"ponse hello",
                     lobby.RESPONSE + b" \x00\n", lobby.RESPONSE + b" " + bytes(1024), EMPTY):
            self.assertIsNone(self.local.receive(1, "server", data))
        self.assertEqual(self.local.phase, "settings")
        self.assertIsNone(self.local.receive(2, "server", SETTINGS))
        self.assertEqual(self.local.stop, "settings_timeout")

    def test_dedicated_refusal_is_terminal_and_cannot_open_transport(self):
        self.local.receive(0, "client", REQUEST)
        self.local.receive(0, "server", EMPTY)
        self.assertEqual(self.local.receive(1, "server", lobby.DISCONNECT), ("client", lobby.DISCONNECT))
        self.assertIsNone(self.local.receive(1, "server", SETTINGS))
        self.assertEqual(self.local.stop, "host_disconnect")
        self.assertIsNone(self.local.settings)

    def test_selection_and_query_timeouts_ignore_late_data(self):
        self.lan.receive(1, "client", SEARCH)
        self.assertIsNone(self.lan.receive(3, "server", HOST))
        self.assertEqual(self.lan.stop, "discovery_timeout")
        self.local.receive(3, "client", REQUEST)
        self.assertIsNone(self.local.receive(5.1, "server", EMPTY))
        self.assertEqual(self.local.stop, "check_host_timeout")

    def test_time_rate_packet_and_byte_limits(self):
        self.assertIsNone(self.lan.receive(120, "client", SEARCH))
        self.assertEqual(self.lan.stop, "duration")
        for _ in range(251):
            self.local.receive(0.5, "client", b"ignored")
        self.assertEqual(self.local.stop, "rate_limit")
        for cap in ("MAX_BYTES", "MAX_PACKETS"):
            with patch.object(lobby, cap, 1):
                w = lobby.Window(0, EMPTY, None)
                w.receive(0, "client", b"x")
                self.assertIsNone(w.receive(0, "client", REQUEST))
                self.assertEqual(w.stop, "traffic_limit")

    def test_route_keeps_one_backend_and_pins_client_endpoint(self):
        front, upstream = MagicMock(), MagicMock()
        front.recvfrom.side_effect = [(SEARCH, ("192.168.10.99", 17476)), (SEARCH, (PEER[0], 17477)),
                                      (SEARCH, PEER), (REQUEST, PEER), (b"next", PEER)]
        upstream.recv.side_effect = [HOST, HOST, SETTINGS, lobby.DISCONNECT]
        events = [front, front, front, upstream, front, upstream, upstream, front, upstream]
        with patch.object(lobby.select, "select", side_effect=[([sock], [], []) for sock in events]), \
                patch.object(lobby.time, "monotonic", return_value=0):
            result = lobby.serve(front, upstream, PEER, self.lan)
        self.assertEqual(result["phase"], "transport")
        self.assertEqual(front.sendto.call_args_list,
                         [call(LISTING, PEER), call(SETTINGS, PEER), call(lobby.DISCONNECT, PEER)])
        self.assertEqual(upstream.send.call_args_list,
                         [call(discovery.T5_QUERY), call(discovery.T5_QUERY), call(REQUEST), call(b"next")])
        self.sockets.assert_not_called()

    def test_queued_replies_do_not_validate_an_unrelated_fresh_request(self):
        front, upstream = MagicMock(), MagicMock()
        front.recvfrom.return_value = (REQUEST, lobby.LOCAL_CLIENT)
        upstream.recv.side_effect = [EMPTY, EMPTY, HOST]
        events = [[front, upstream], [front, upstream], [front], [upstream]]
        with patch.object(lobby.select, "select", side_effect=[(ready, [], []) for ready in events]), \
                patch.object(lobby.time, "monotonic", return_value=0):
            report = lobby.serve(front, upstream, lobby.LOCAL_CLIENT, self.local)
        self.assertEqual(report["stop_reason"], "host_changed")
        self.assertEqual(report["counts"]["unsolicited_replies"], 2)
        upstream.send.assert_called_once_with(discovery.T5_QUERY)
        front.sendto.assert_not_called()

    def test_foreign_traffic_cannot_escape_budget_or_enter_transport(self):
        self.local.receive(0, "client", REQUEST)
        self.local.receive(0, "server", EMPTY)
        self.local.receive(0, "server", SETTINGS)
        with patch.object(lobby, "MAX_PACKETS", 4):
            self.assertIsNone(self.local.receive(0, "foreign", lobby.DISCONNECT))
            self.assertIsNone(self.local.stop)
            self.assertIsNone(self.local.receive(0, "foreign", REQUEST))
            self.assertEqual(self.local.stop, "traffic_limit")

    def test_control_uses_loopback_only_and_does_not_create_a_capture(self):
        front, upstream, status = MagicMock(), MagicMock(), MagicMock()
        self.sockets.side_effect = [front, upstream, status]
        for sock in (front, upstream, status):
            sock.__enter__.return_value = sock
        front.getsockname.return_value = ("127.0.0.1", 50000)
        with patch.object(lobby, "serve", return_value={"phase": "waiting"}) as serve, \
                patch("builtins.open", side_effect=AssertionError("file")):
            kino.run_window(None, EMPTY, 3141)
        front.bind.assert_called_once_with(("127.0.0.1", 0))
        upstream.connect.assert_called_once_with(("127.0.0.1", 28963))
        status.connect.assert_called_once_with(("127.0.0.1", 28963))
        self.assertEqual(serve.call_args.args[2], ("127.0.0.1", 28960))
        front.__exit__.assert_called_once()
        upstream.__exit__.assert_called_once()
        status.__exit__.assert_called_once()

    def test_wrong_profile_or_player_count_prevents_binding(self):
        for args in ((DEVICE, EMPTY, 3141), (None, HOST, 3141), (DEVICE, HOST, 3145),
                     (None, EMPTY, None), (DEVICE, HOST + b"\\secid\\PRIVATE", 3141)):
            with self.assertRaises(ValueError):
                kino.run_window(*args)
        self.sockets.assert_not_called()

    def test_fresh_occupancy_after_transport_never_implies_admission(self):
        with patch.object(kino, "check_route"), patch.object(lobby, "run", side_effect=lambda *a: {
                "phase": "transport", "compatibility_established": False}), \
                patch.object(kino, "fetch", side_effect=[HOST.replace(b"clients\\1", b"clients\\2"),
                                                         HOST.replace(b"T5ZR", b"other"), socket.timeout()]):
            for expected in (2, None, None):
                result = kino.run_window(DEVICE, HOST, 3141)
                self.assertEqual(result["clients_at_end"], expected)
                self.assertFalse(result["compatibility_established"])

    def test_peak_occupancy_survives_departure_and_sampling_is_bounded(self):
        status = MagicMock()
        status.recv.side_effect = [HOST.replace(b"clients\\1", b"clients\\2"), HOST]
        monitor = lobby.Occupancy(status, HOST)
        monitor.poll(1)
        monitor.poll(2)
        monitor.read(2.1)
        monitor.poll(5.9)
        status.send.assert_called_once_with(discovery.T5_QUERY)
        monitor.poll(6)
        monitor.read(6.1)
        self.assertEqual(monitor.report(), {"initial": 1, "peak_observed": 2, "samples": 2, "error": None})
        monitor.poll(11)
        monitor.poll(13)
        monitor.poll(20)
        self.assertEqual(monitor.error, "timeout")
        self.assertEqual(status.send.call_count, 3)

    def test_monitor_ignores_changed_host_and_invalid_or_late_answers(self):
        for reply, when, reason in ((HOST.replace(b"T5ZR", b"PRIVATE"), 1, "host_changed"),
                                    (b"PRIVATE", 1, "invalid_reply"), (HOST, 2, "unexpected_or_late_reply")):
            status = MagicMock()
            status.recv.return_value = reply
            monitor = lobby.Occupancy(status, HOST)
            monitor.poll(0)
            monitor.read(when)
            self.assertEqual(monitor.error, reason)
            self.assertIsNone(monitor.peak)
            self.assertNotIn("PRIVATE", json.dumps(monitor.report()))

    def test_only_status_socket_collects_occupancy_in_transport(self):
        front, upstream, status = MagicMock(), MagicMock(), MagicMock()
        front.recvfrom.side_effect = [(REQUEST, lobby.LOCAL_CLIENT), (lobby.DISCONNECT, lobby.LOCAL_CLIENT)]
        upstream.recv.side_effect = [EMPTY, SETTINGS]
        status.recv.return_value = HOST
        monitor = lobby.Occupancy(status, EMPTY)
        events = [front, upstream, upstream, status, front]
        with patch.object(lobby.select, "select", side_effect=[([sock], [], []) for sock in events]) as wait, \
                patch.object(lobby.time, "monotonic", return_value=0):
            report = lobby.serve(front, upstream, lobby.LOCAL_CLIENT, self.local, monitor)
        self.assertEqual(report["phase"], "transport")
        self.assertEqual(monitor.peak, 1)
        self.assertEqual([len(c.args[0]) for c in wait.call_args_list], [2, 2, 2, 3, 2])
        status.send.assert_called_once_with(discovery.T5_QUERY)
        front.sendto.assert_called_once_with(SETTINGS, lobby.LOCAL_CLIENT)
        self.assertEqual(upstream.send.call_args_list,
                         [call(discovery.T5_QUERY), call(REQUEST), call(lobby.DISCONNECT)])

    def test_mode_conflicts_refused_before_any_socket(self):
        options = ["--server-log", "server.log"]
        for args in (["--lobby-window"], ["--local-join-control", "--wait-for-player"],
                     ["--local-join-control", "--ps5", str(DEVICE)], ["--send-once", "--lobby-window"],
                     ["--lobby-window", "--ps5", str(DEVICE), "--observe-followup"]):
            with self.assertRaises(SystemExit):
                kino.main(options + args)
        self.sockets.assert_not_called()

    def test_window_cli_waits_for_host_but_control_starts_empty(self):
        options = ["--server-log", "server.log"]
        with patch.object(kino, "fetch", return_value=EMPTY), patch.object(kino, "log_protocol", return_value=3141), \
                patch.object(kino, "wait_for_player", return_value=HOST) as wait, \
                patch.object(kino, "run_window", return_value={"phase": "waiting"}) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            kino.main(options + ["--local-join-control"])
            kino.main(options + ["--ps5", str(DEVICE), "--lobby-window"])
        wait.assert_called_once_with(EMPTY)
        self.assertEqual(run.call_args_list, [call(None, EMPTY, 3141), call(DEVICE, HOST, 3141)])


if __name__ == "__main__":
    unittest.main()
