"""Rehearse both launcher paths without opening a socket or starting the game."""

import contextlib
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch

from tools.lan_bridge import campaign, compat, discovery, kino, lobby, session


DEVICE = compat.lan_interface("192.168.10.2/24")
EMPTY = discovery.INFO_RESPONSE + b"\\".join(v for pair in kino.PUBLIC_KINO.items() for v in pair)
HOST = EMPTY.replace(b"clients\\0", b"clients\\1")
SEARCH = discovery.FRAMED_GETINFO_PREFIX + b"??"
SETTINGS = lobby.RESPONSE + b' "zombie_theater" "zom" "PRIVATE"'
HOST_SETTINGS = (lobby.RESPONSE + b' "" "T5ZR-local-test" "zombie_theater" "zom" PRIVATE').ljust(82, b"x")


class CampaignTests(unittest.TestCase):
    def setUp(self):
        resources = contextlib.ExitStack()
        self.addCleanup(resources.close)
        enter = resources.enter_context
        self.network = enter(patch("socket.socket", side_effect=AssertionError("network")))
        self.out = enter(contextlib.redirect_stdout(io.StringIO()))
        self.err = enter(contextlib.redirect_stderr(io.StringIO()))
        self.root = Path(enter(tempfile.TemporaryDirectory(dir=Path.cwd()))).resolve()
        enter(patch.object(campaign, "ROOT", self.root))
        self.profile = self.root / ".lan-bridge-local" / ("t5zr_loop_" + "a" * 32)
        self.log = self.profile / "main" / "console.log"
        self.log.parent.mkdir(parents=True)
        self.log.write_bytes(b'PRIVATE_CLIENT\nprotocol "3141"\n')
        self.args = ["--live", "--server-log", str(self.log)]
        self.ps5 = self.args + ["--ps5", str(DEVICE)]
        self.output = self.profile / "bilan-kino.json"

    def test_five_distinct_public_variants_keep_real_values_only(self):
        variants = kino.listing_variants(HOST, 3141)
        self.assertEqual(list(variants), list(campaign.LABELS))
        self.assertEqual(len(set(variants.values())), 5)
        self.assertEqual(variants["direct_t5"], HOST)
        self.assertEqual(variants["framed_public"], kino.public_listing(HOST, 3141))
        for name, packet in variants.items():
            fields = discovery.fields(packet, framed=name.startswith("framed"))
            exchange = session.Exchange()
            exchange.search(1)
            exchange.reply(2, packet)
            self.assertEqual(exchange.counts["listings"], 1)
            self.assertEqual(exchange.last_listing["protocol"], None if name.endswith("_t5") else 3141)
            self.assertFalse(set(fields).intersection(discovery.SESSION))
            self.assertNotIn(b"hw", fields)
            self.assertEqual(fields[b"clients"], b"1")
            self.assertEqual(fields[b"mapname"], b"zombie_theater")
            if name.endswith("_t5"):
                self.assertNotIn(b"protocol", fields)
            else:
                self.assertEqual(fields[b"protocol"], b"3141")
                self.assertEqual(fields[b"challenge"], b"xxx")
        for data in (HOST + b"\\secid\\PRIVATE", HOST.replace(b"T5ZR", b"PRIVATE")):
            with self.assertRaises(ValueError):
                kino.listing_variants(data, 3141)
        with self.assertRaises(ValueError):
            kino.listing_variants(HOST, 3145)

    def test_preview_never_forwards_a_join_and_closes_at_the_limit(self):
        for listing in kino.listing_variants(HOST, 3141).values():
            state = lobby.Window(0, HOST, listing, preview=True)
            for now in range(3):
                self.assertEqual(state.receive(now, "client", SEARCH), ("server", discovery.T5_QUERY))
                self.assertIsNone(state.receive(now, "client", lobby.REQUEST))
                self.assertEqual(state.receive(now + 0.1, "server", HOST), ("client", listing))
                self.assertIsNone(state.receive(now + 0.2, "client", lobby.REQUEST))
            self.assertIsNone(state.receive(4, "client", SEARCH))
            self.assertIsNone(state.receive(5, "server", SETTINGS))
            self.assertIsNone(state.receive(15, "client", SEARCH))
            self.assertEqual(state.stop, "duration")
            self.assertEqual(state.counts["listings"], 3)
            self.assertEqual(state.counts["request_during_preview"], 6)
            self.assertNotEqual(state.phase, "transport")

    def test_preview_starts_once_on_the_first_recognized_search(self):
        state = lobby.Window(0, HOST, b"listing", preview=True, wait_for_search=True)
        self.assertIsNone(state.receive(10, "other_port", SEARCH))
        self.assertIsNone(state.receive(20, "client", b"unrecognized"))
        self.assertEqual(state.deadline, 45)
        self.assertEqual(state.receive(41, "client", SEARCH), ("server", discovery.T5_QUERY))
        self.assertEqual(state.receive(41.1, "server", HOST), ("client", b"listing"))
        self.assertEqual(state.receive(53, "client", SEARCH), ("server", discovery.T5_QUERY))
        state.receive(53.1, "server", HOST)
        self.assertEqual(state.deadline, 56)
        state.tick(56)
        self.assertEqual(state.stop, "duration")
        idle = lobby.Window(0, HOST, b"listing", preview=True, wait_for_search=True)
        self.assertIsNone(idle.receive(45, "client", SEARCH))
        self.assertEqual(idle.stop, "duration")
        with self.assertRaises(ValueError):
            lobby.Window(0, HOST, b"listing", wait_for_search=True)

    def test_silent_control_stops_after_four_valid_searches(self):
        with patch.object(campaign.framed, "listen", return_value=[
                (17477, SEARCH), (17476, b"unexpected"), *[(17476, SEARCH)] * 8]) as listen:
            row = campaign.silent_control(DEVICE)
        listen.assert_called_once_with(DEVICE, 45)
        self.assertEqual((row["searches"], row["same_ip_other_port"], row["listings"]), (4, 1, 0))

    def test_settings_classification_and_wrong_port(self):
        self.assertEqual(lobby.settings_format(SETTINGS), "quoted")
        self.assertEqual(lobby.settings_format(lobby.RESPONSE + b" zombie_theater zom"), "plain")
        self.assertEqual(lobby.settings_format(lobby.RESPONSE + b' "zom" "zombie_theater"'), "reversed")
        self.assertIsNone(lobby.settings_format(lobby.RESPONSE + b"ponse PRIVATE"))
        state = lobby.Window(0, EMPTY, None)
        self.assertIsNone(state.receive(0, "other_port", lobby.REQUEST))
        self.assertEqual(state.counts["same_ip_other_port"], 1)
        self.assertEqual(state.phase, "waiting")

    def test_measured_test_host_settings_after_rechecking_kino(self):
        self.assertEqual(lobby.settings_format(HOST_SETTINGS), "quoted_test_host")
        self.assertEqual(lobby.settings_shape(HOST_SETTINGS), "kino_zombies")
        state = lobby.Window(0, HOST, kino.public_listing(HOST, 3141))
        for side, data in (("client", SEARCH), ("server", HOST), ("client", lobby.REQUEST), ("server", HOST)):
            state.receive(0, side, data)
        self.assertEqual(state.receive(1, "server", HOST_SETTINGS), ("client", HOST_SETTINGS))
        self.assertEqual(state.phase, "transport")
        self.assertNotIn("PRIVATE", json.dumps(state.report()))

    def test_reject_changed_or_truncated_test_host_settings(self):
        for old, new in ((b'""', b'"x'), (b"T5ZR-local-test", b"T5ZR-local-TEST"),
                         (b"zombie_theater", b"zombie_factory"), (b'"zom"', b'"ctf"'),
                         (b'"zom" ', b'"zomx"'), (b'"zom" ', b'"zo"  ')):
            with self.subTest(field=old, replacement=new):
                reply = HOST_SETTINGS.replace(old, new)
                self.assertEqual(len(reply), 82)
                self.assertEqual(lobby.settings_format(reply), "unclassified")
                self.assertNotEqual(lobby.settings_shape(reply), "kino_zombies")
        for length in range(len(HOST_SETTINGS)):
            self.assertNotEqual(lobby.settings_shape(HOST_SETTINGS[:length]), "kino_zombies")
        self.assertNotEqual(lobby.settings_shape(HOST_SETTINGS + b"x"), "kino_zombies")

    def test_lan_transport_excludes_admin_or_unexpected_oob_commands(self):
        state = lobby.Window(0, HOST, kino.public_listing(HOST, 3141))
        for side, data in (("client", SEARCH), ("server", HOST), ("client", lobby.REQUEST),
                           ("server", HOST), ("server", SETTINGS)):
            state.receive(0, side, data)
        self.assertEqual(state.phase, "transport")
        for message in (b"rcon", b"getstatus", b"status", b"connectOther", b"PRIVATE"):
            self.assertIsNone(state.receive(1, "client", discovery.OOB + message))
        self.assertEqual(state.counts["blocked_commands"], 5)
        self.assertEqual(state.receive(1, "client", lobby.DISCONNECT), ("server", lobby.DISCONNECT))

    def test_fixed_probes_only_to_loopback_no_private_arguments(self):
        with self.assertRaises(ValueError):
            campaign.pc_probe(b"other")
        self.network.assert_not_called()
        self.network.side_effect = None
        sock = self.network.return_value.__enter__.return_value
        sock.recv.side_effect = [socket.timeout(), SETTINGS]
        result = campaign.controls(HOST, 3141)
        self.assertEqual(sock.connect.call_args_list, [call(("127.0.0.1", 28963))] * 2)
        self.assertEqual(sock.send.call_args_list, [call(discovery.OOB + b"2getinfo xxx"), call(lobby.REQUEST)])
        self.assertEqual(result["settings"]["result"], "quoted")
        self.assertEqual(result["numbered_getinfo"]["result"], "timeout")
        self.assertNotIn("PRIVATE", json.dumps(result))

    def rehearsal(self, answers, *, samples=None, in_game=False):
        def fake_preview(reference, listing, device, *, preview):
            self.assertTrue(preview)
            self.assertEqual(device, DEVICE)
            state = lobby.Window(0, reference, listing, preview=True)
            state.receive(1, "client", SEARCH)
            state.receive(1.1, "server", HOST)
            state.tick(16)
            return state.report()

        flow = {"phase": "transport", "stop_reason": "duration", "settings_shape": "kino_zombies",
                "counts": {"direct_requests": 1, "PRIVATE": 123}, "clients_at_end": 1,
                "occupancy": {"peak_observed": 2, "samples": 5, "error": None}, "unused": "PRIVATE"}
        samples = [(17476, SEARCH)] if samples is None else samples
        with patch("builtins.input", side_effect=answers), patch.object(kino, "fetch", return_value=HOST), \
                patch.object(campaign, "pc_probe", return_value={"result": "timeout"}), \
                patch.object(kino, "check_route"), patch.object(campaign.framed, "listen", return_value=samples), \
                patch.object(lobby, "run", side_effect=fake_preview) as preview, \
                patch.object(kino, "run_window", return_value=flow) as join:
            self.assertEqual(campaign.main(self.ps5), 0)
        self.assertEqual(join.called, in_game)
        self.network.assert_not_called()
        summary = self.output.read_text(encoding="utf-8")
        self.assertNotIn("T5ZR-local-test", summary + self.out.getvalue())
        for private in (str(DEVICE.ip), "PRIVATE", "console.log", self.profile.name, "payload"):
            self.assertNotIn(private, summary + self.out.getvalue() + self.err.getvalue())
        self.assertEqual(json.loads(summary), json.loads(self.out.getvalue()))
        return json.loads(summary), preview, join

    def test_empty_list_full_rehearsal_preserves_order(self):
        report, preview, _ = self.rehearsal(["", "n"] * 6 + [""])
        self.assertEqual(report["outcome"], "all_empty")
        self.assertEqual(preview.call_count, 5)
        self.assertEqual([row["variant"] for row in report["trials"]], ["silent", *campaign.LABELS])
        self.assertFalse(report["compatibility_established"])
        self.assertNotIn("native_control", report)

    def test_error_on_one_variant_does_not_prevent_testing_the_others(self):
        report, preview, _ = self.rehearsal(["", "n", "", "e"] + ["", "n"] * 4 + [""])
        self.assertEqual(preview.call_count, 5)
        self.assertEqual(report["outcome"], "screen_errors")
        self.assertNotIn("native_control", report)

    def test_native_reference_uses_only_two_matching_fresh_searches_and_one_explicit_broadcast(self):
        peer = (str(DEVICE.ip), 17476)
        route, source = MagicMock(), MagicMock()
        self.network.side_effect = [route, source]
        for sock in (route, source):
            sock.__enter__.return_value = sock
        route.getsockname.return_value = ("192.168.10.3", 49000)
        native = (kino.public_listing(HOST, 3141).replace(b"3141", b"3145").replace(b"T5ZR-local-test", b"PRIVATE")
                  + b"\\hw\\10\\secid\\PRIVATE_ID\\seckey\\PRIVATE_K\\hostaddr\\PRIVATE_ADDR")
        source.recvfrom.side_effect = [(native, (peer[0], 1024)), (b"other", ("192.168.10.4", 17476)), (native, peer)]
        with patch.object(kino, "check_route", return_value=peer), \
                patch.object(campaign.framed, "listen", return_value=[(17476, SEARCH)] * 2), \
                patch("builtins.input", side_effect=["", "o"]):
            result = campaign.native_reference(DEVICE)
        self.assertEqual(result["protocol"], 3145)
        self.assertTrue(result["public_order_matches"])
        self.assertEqual(result["session"]["state"], "present_unverified")
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("192.168.", json.dumps(result))
        source.bind.assert_called_once_with(("192.168.10.3", 17476))
        source.sendto.assert_called_once_with(SEARCH, ("192.168.10.255", 17476))
        route.sendto.assert_not_called()

    def test_incomplete_inconsistent_expired_or_cancelled_control_never_broadcasts(self):
        packet = (17476, SEARCH)
        for packets, expected in (([], "insufficient_searches"), ([packet], "insufficient_searches"),
                                  ([packet, (17476, SEARCH[:-1] + b"!")], "inconsistent_search"),
                                  ([(17477, SEARCH)], "inconsistent_search"), ([packet] * 2, "expired_search")):
            with patch.object(kino, "check_route"), patch.object(campaign.framed, "listen", return_value=packets), \
                    patch("builtins.input", side_effect=["", "o"]), \
                    patch.object(campaign.time, "monotonic", side_effect=[0, 90]):
                self.assertEqual(campaign.native_reference(DEVICE)["result"], expected)
        with patch.object(kino, "check_route"), patch.object(campaign.framed, "listen", return_value=[packet] * 2), \
                patch("builtins.input", side_effect=["", "q"]), self.assertRaises(EOFError):
            campaign.native_reference(DEVICE)
        self.network.assert_not_called()

    def test_reference_refuses_large_subnets_and_hides_nonconforming_replies(self):
        with patch.object(kino, "check_route"):
            result = campaign.native_reference(compat.lan_interface("192.168.10.2/16"))
        self.assertEqual(result["result"], "subnet_too_large")
        for data in (b"PRIVATE", discovery.FRAMED_INFO_RESPONSE + b"PRIVATE", kino.public_listing(EMPTY, 3141)):
            self.assertNotIn("PRIVATE", json.dumps(campaign.reference_summary(data)))
            self.assertNotEqual(campaign.reference_summary(data)["result"], "kino_reference")

    def test_visible_in_silent_control_does_not_send_any_listing(self):
        report, preview, _ = self.rehearsal(["", "v"])
        self.assertEqual(report["outcome"], "visible_without_reply")
        preview.assert_not_called()

    def test_missing_traffic_cannot_score_as_empty(self):
        report, preview, _ = self.rehearsal(["", "n", "r", "", "n"], samples=[(17477, SEARCH)])
        preview.assert_not_called()
        self.assertEqual(report["outcome"], "inconclusive")
        self.assertEqual(report["trials"][0]["same_ip_other_port"], 1)

    def test_visibility_without_join_does_not_open_transport(self):
        report, preview, _ = self.rehearsal(["", "n", "", "v", "f"])
        self.assertEqual(report["outcome"], "visible_only")
        self.assertEqual(preview.call_count, 1)

    def test_confirmed_join_keeps_selected_variant_and_separates_screen_from_peak(self):
        report, preview, join = self.rehearsal(["", "n", "", "n", "", "v", "j", "e"], in_game=True)
        self.assertEqual(preview.call_count, 2)
        join.assert_called_once_with(DEVICE, HOST, 3141, variant="direct_public")
        self.assertEqual(report["outcome"], "two_seats_observed")
        self.assertEqual(report["join"]["screen"], "error")
        self.assertEqual(report["join"]["peak"], 2)
        self.assertFalse(report["compatibility_established"])

    def test_final_occupancy_is_counted_and_host_change_takes_precedence(self):
        flow = {"phase": "transport", "stop_reason": "duration", "settings_shape": "kino_zombies",
                "counts": {}, "clients_at_end": 2, "occupancy": {"peak_observed": 1, "samples": 5, "error": None}}
        with patch.object(kino, "fetch", return_value=HOST), patch.object(kino, "run_window", return_value=flow), \
                patch("builtins.input", return_value="i"):
            self.assertEqual(campaign.try_join({}, DEVICE, HOST, 3141, "direct_t5"), "two_seats_observed")
            flow["occupancy"]["error"] = "host_changed"
            self.assertEqual(campaign.try_join({}, DEVICE, HOST, 3141, "direct_t5"), "host_changed")

    def test_partial_report_kept_on_stop_no_raw_answers(self):
        result, _, _ = self.rehearsal(["", "n", "", "PRIVATE", "q"])
        self.assertEqual(result["outcome"], "stopped")
        self.assertEqual(len(result["trials"]), 2)
        with self.assertRaises(SystemExit):
            campaign.main(self.ps5)
        self.assertEqual(json.loads(self.output.read_text()), result)

    def test_reject_unexpected_version_and_paths_before_network(self):
        self.log.write_bytes(b'protocol "3145"\n')
        self.assertEqual(campaign.main(self.ps5), 1)
        self.assertEqual(json.loads(self.output.read_text())["outcome"], "unexpected_protocol")
        for args in (["--live", "--server-log", str(self.root / "PRIVATE")], self.args + ["--ps5", "8.8.8.8/24"],
                     self.args + ["--ps5", "127.0.0.2/8"], ["--demo", "--server-log", str(self.log)]):
            with self.assertRaises(SystemExit):
                campaign.main(args)
        self.assertNotIn("PRIVATE", self.err.getvalue())
        self.network.assert_not_called()

    def test_empty_control_then_changed_host_stops_before_lan_trial(self):
        with patch.object(kino, "fetch", side_effect=[EMPTY, EMPTY]), \
                patch.object(campaign, "pc_probe", return_value={"result": "timeout"}), \
                patch.object(kino, "wait_for_player", return_value=HOST), patch.object(kino, "check_route"), \
                patch("builtins.input", return_value=""):
            self.assertEqual(campaign.main(self.ps5), 1)
        report = json.loads(self.output.read_text())
        self.assertEqual((report["pc"]["clients"], report["occupied"]["clients"]), (0, 1))
        self.assertEqual(report["outcome"], "host_changed")
        self.assertFalse(report["trials"])
        self.network.assert_not_called()

    def test_pc_only_and_demo_do_not_use_the_console(self):
        with patch.object(kino, "fetch", return_value=EMPTY), \
                patch.object(campaign, "pc_probe", return_value={"result": "timeout"}), \
                patch("builtins.input", return_value="f"):
            self.assertEqual(campaign.main(self.args), 0)
        self.assertEqual(json.loads(self.output.read_text())["outcome"], "pc_only")
        report = campaign.demo()
        self.assertEqual(report["input"], "synthetic")
        self.assertEqual([row["bytes"] for row in report["trials"]], [135, 132, 133, 136, 164])
        self.network.assert_not_called()

    def test_pc_relay_remains_loopback_only(self):
        with patch.object(kino, "fetch", return_value=EMPTY), \
                patch.object(campaign, "pc_probe", return_value={"result": "timeout"}), \
                patch.object(kino, "run_window", return_value=lobby.Window(0, EMPTY, None).report()) as relay, \
                patch("builtins.input", return_value="r"):
            self.assertEqual(campaign.main(self.args), 0)
        relay.assert_called_once_with(None, EMPTY, 3141)
        self.assertEqual(json.loads(self.output.read_text())["outcome"], "pc_relay_measured")
        self.network.assert_not_called()

    def test_console_lan_requires_live_private_small_subnet_and_fresh_report(self):
        for args in (["--demo"], ["--demo", "--ps5", str(DEVICE)], self.args,
                     self.args + ["--ps5", "192.168.10.2/23"], self.args + ["--ps5", "192.168.10.2/31"],
                     self.args + ["--ps5", "127.0.0.2/24"], self.args + ["--ps5", "8.8.8.8/24"]):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                campaign.main(args + ["--console-lan"])
        self.assertFalse(self.output.exists())
        self.output.write_bytes(b"KEEP")
        with self.assertRaises(SystemExit):
            campaign.main(self.ps5 + ["--console-lan"])
        self.assertEqual(self.output.read_bytes(), b"KEEP")
        self.network.assert_not_called()

    def test_console_lan_rejects_non_t5_server_before_network(self):
        self.log.write_bytes(b'protocol "3145"\n')
        self.assertEqual(campaign.main(self.ps5 + ["--console-lan"]), 1)
        self.assertEqual(json.loads(self.output.read_text())["outcome"], "unexpected_protocol")
        self.network.assert_not_called()

    def console_rehearsal(self, answers, *, occupied=HOST, error=None):
        route = {"stop": "duration", "searches": 4, "listings": 2, "reply_ms": [101, 100],
                 "address": str(DEVICE.ip), "payload": b"PRIVATE"}
        flow = {"phase": "transport", "stop_reason": "duration", "settings_shape": "kino_zombies",
                "counts": {"direct_requests": 1, "other_arrivals": 3, "PRIVATE": 42},
                "occupancy": {"peak_observed": 2, "samples": 5, "error": None}, "data": b"PRIVATE"}
        address = {**route, "endpoint_packets": 4, "first_size": 30, "from_game_port": True, "port": 55555}
        with patch("builtins.input", side_effect=answers), patch.object(kino, "fetch", return_value=EMPTY), \
                patch.object(kino, "wait_for_player", return_value=occupied) as wait, \
                patch.object(campaign, "pc_probe", return_value={"result": "timeout"}), \
                patch.object(campaign, "lan_trials", side_effect=AssertionError("legacy mode")), \
                patch.object(campaign.route_preview, "preview", return_value=route) as preview, \
                patch.object(campaign.route_preview, "join", return_value=flow) as join, \
                patch.object(campaign.route_preview, "endpoint_control", return_value=address,
                             side_effect=error) as endpoint:
            code = campaign.main(self.ps5 + ["--console-lan"])
        wait.assert_called_once_with(EMPTY)
        self.network.assert_not_called()
        summary = self.output.read_text(encoding="utf-8")
        report = json.loads(summary)
        self.assertEqual(report, json.loads(self.out.getvalue()))
        self.assertFalse(report["compatibility_established"])
        self.assertEqual(report["pc"]["clients"], 0)
        for marker in ("PRIVATE", "55555", str(DEVICE.ip), "payload"):
            self.assertNotIn(marker, summary + self.err.getvalue())
        return code, report, preview, join, endpoint

    def test_console_lan_waits_for_one_player_before_preview(self):
        code, report, preview, join, endpoint = self.console_rehearsal([], occupied=EMPTY)
        self.assertEqual((code, report["outcome"]), (1, "host_changed"))
        for action in (preview, join, endpoint):
            action.assert_not_called()

    def test_console_lan_quit_before_preview_never_broadcasts(self):
        code, report, preview, join, endpoint = self.console_rehearsal(["q"])
        self.assertEqual((code, report["outcome"]), (0, "stopped"))
        for action in (preview, join, endpoint):
            action.assert_not_called()

    def test_console_lan_only_preview_until_visible_and_selected(self):
        for screen, sent, stop, outcome in (("v", 0, "no_query", "visible_without_reply"),
                                           ("n", 0, "no_query", "inconclusive"),
                                           ("v", 1, "network_error", "check_host_or_network"),
                                           ("v", 1, "host_changed", "host_changed"),
                                           ("n", 2, "duration", "console_empty"),
                                           ("i", 1, "duration", "inconclusive"),
                                           ("e", 1, "duration", "screen_errors")):
            result = {"searches": sent, "listings": sent, "stop": stop}
            with self.subTest(outcome=outcome), patch("builtins.input", side_effect=["", screen]), \
                    patch.object(campaign.route_preview, "preview", return_value=result), \
                    patch.object(campaign.route_preview, "join") as join, \
                    patch.object(campaign.route_preview, "endpoint_control") as endpoint:
                self.assertEqual(campaign.console_trial({"trials": []}, self.log, DEVICE), outcome)
                join.assert_not_called()
                endpoint.assert_not_called()

    def test_console_lan_visible_only_reproduces_discovery_profile(self):
        code, report, preview, join, endpoint = self.console_rehearsal(["", "v", "f"])
        preview.assert_called_once_with(DEVICE, self.log, broadcast=True, delay_ms=100,
                                        console_discovery=True, checksum=True)
        self.assertEqual((code, report["outcome"]), (0, "visible_only"))
        row, = report["trials"]
        self.assertEqual((row["server_protocol"], row["discovery_protocol"]), (3141, 3145))
        self.assertEqual((row["listings"], row["screen"]), (2, "visible"))
        self.assertIn("trois annonces", self.err.getvalue())
        join.assert_not_called()
        endpoint.assert_not_called()

    def test_console_lan_join_retains_observation_separately_from_server_peak(self):
        code, report, _, join, endpoint = self.console_rehearsal(["", "v", "j", "e"])
        self.assertEqual((code, report["outcome"]), (0, "two_seats_observed"))
        join.assert_called_once_with(DEVICE, self.log)
        endpoint.assert_not_called()
        self.assertEqual(report["join"]["screen"], "error")
        self.assertEqual(report["join"]["other_arrivals"], 3)

    def test_console_lan_endpoint_is_explicit_receive_only(self):
        code, report, _, join, endpoint = self.console_rehearsal(["", "v", "PRIVATE", "a"])
        self.assertEqual((code, report["outcome"]), (0, "endpoint_measured"))
        endpoint.assert_called_once_with(DEVICE, self.log)
        join.assert_not_called()
        self.assertEqual(report["endpoint_control"]["endpoint_packets"], 4)
        self.assertIn("IPv4 privée du PC", self.err.getvalue())
        self.assertIn("port temporaire", self.err.getvalue())

    def test_console_lan_endpoint_error_preserves_preview_and_omits_details(self):
        code, report, _, join, _ = self.console_rehearsal(["", "v", "a"], error=OSError("PRIVATE"))
        self.assertEqual((code, report["outcome"]), (1, "check_host_or_network"))
        self.assertEqual(report["trials"][0]["screen"], "visible")
        join.assert_not_called()

    def test_address_confirmation_requires_a_separate_choice(self):
        code, report, _, join, endpoint = self.console_rehearsal(["", "v", "r"])
        self.assertEqual((code, report["outcome"]), (0, "endpoint_measured"))
        endpoint.assert_called_once_with(DEVICE, self.log, acknowledge=True)
        join.assert_not_called()


if __name__ == "__main__":
    unittest.main()
