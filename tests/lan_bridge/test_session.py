"""Synthetic, offline BO1 discovery tests. No game, traffic or captured identifiers."""

import base64
import contextlib
import io
import ipaddress
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.lan_bridge import analyze, compat, discovery, kino, private_lobby, session


DEVICE = compat.lan_interface("192.168.10.2/24")
HOST = ipaddress.IPv4Address("192.168.10.3")
C = (str(DEVICE.ip), 17476)
P = (str(HOST), 17476)
B = ("192.168.10.255", 17476)
SEARCH = b"\x00\x04" + b"\xff" * 4 + b"2getinfo xxx\x00\xff"
CHECKED_SEARCH = SEARCH[:-2] + discovery.lan_checksum(SEARCH[2:-2])
DIRECT = (discovery.INFO_RESPONSE + b"hostname\\T5ZR-local-test\\mapname\\zombie_theater"
          b"\\gametype\\zom\\game\\\\pswrd\\0\\clients\\1\\com_maxclients\\4\\voice\\1\\pure\\0")
TRANSLATED = kino.public_listing(DIRECT, 3141)
NATIVE = (discovery.FRAMED_INFO_RESPONSE + b"challenge\\xxx\\protocol\\3145\\hostname\\PRIVATE_NAME"
          b"\\mapname\\zombie_theater\\clients\\1\\com_maxclients\\4\\gametype\\zom\\hw\\10"
          b"\\seckey\\PRIVATE_K\\secid\\PRIVATE_ID\\hostaddr\\PRIVATE_ADDR\x00\x01")


class SessionTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.socket = stack.enter_context(patch("socket.socket", side_effect=AssertionError("network")))
        self.directory = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=Path.cwd())))
        self.obs = session.Observation(DEVICE, HOST)

    def tearDown(self):
        self.socket.assert_not_called()

    def write(self, packets, *, name="PRIVATE.jsonl", header=None, summary=None):
        rows = [{"event": "session", "timestamp_ns": 1, "mode": "capture",
                 "hosts": [C[0], P[0]], "interface": "PRIVATE", **(header or {})}]
        for timestamp, source, destination, data in packets:
            rows.append({"event": "datagram", "timestamp_ns": timestamp, "direction": "observed",
                         "source": source, "destination": destination,
                         "payload_b64": base64.b64encode(data).decode()})
        rows.append({"event": "summary", "timestamp_ns": 100, "packets": len(packets),
                     "stop_reason": "duration", **(summary or {})})
        path = self.directory / name
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    def test_exact_search_shape_only_and_no_trailer_in_translation(self):
        self.assertEqual(len(SEARCH), 20)
        for tail in (b"\\\0", b"xx", b"\xff\x01"):
            self.assertEqual(discovery.t5_query(SEARCH[:-2] + tail), b"\xff" * 4 + b"getinfo xxx")
        for data in (SEARCH[:-1], SEARCH + b"x", SEARCH[2:], SEARCH.replace(b"xxx", b"yyy"),
                     SEARCH.replace(b"2get", b"3get"), discovery.T5_QUERY):
            self.assertIsNone(discovery.t5_query(data))

    def test_version_source_is_independent_of_envelope(self):
        self.assertEqual(discovery.describe(DIRECT, framed=False)["protocol_source"], "unknown")
        host = discovery.describe(DIRECT, framed=False, log_protocol=3141)
        self.assertEqual((host["protocol_source"], host["protocol"]), ("log", 3141))
        translated = discovery.describe(TRANSLATED, framed=True)
        self.assertEqual((translated["protocol_source"], translated["protocol"]), ("wire", 3141))
        self.assertEqual(translated["session"]["state"], "absent")
        self.assertEqual(translated["missing_ps5_fields"], ["hostaddr", "hw", "secid", "seckey"])
        self.assertEqual(kino.compare(DIRECT, 3141)["translated_listing"], translated)
        with self.assertRaises(ValueError):
            discovery.describe(DIRECT + b"\\protocol\\3145", framed=False, log_protocol=3141)
        with self.assertRaises(ValueError):
            discovery.describe(NATIVE, framed=True, log_protocol=3145)
        with self.assertRaises(ValueError):
            discovery.describe(DIRECT + b"\\challenge\\yyy", framed=False)

    def test_log_protocol_requires_consistent_numeric_values(self):
        log = self.directory / "server.log"
        line = b'  protocol "3141"\r\n'
        log.write_bytes(b'other "100"\n' + line + line)
        self.assertEqual(kino.log_protocol(log), 3141)
        log.write_bytes(b'other "3141"\n')
        self.assertIsNone(kino.log_protocol(log))
        for value in (b"0", b"03141", b"3145", b"-1", b"2147483648", b"a", b""):
            log.write_bytes(line + b'protocol "' + value + b'"\n')
            with self.assertRaises(ValueError):
                kino.log_protocol(log)
        for version in (3145, 3141.0, None, 0):
            with self.assertRaises(ValueError):
                kino.send_once(DEVICE, DIRECT, version)

    def test_session_projection_distinguishes_empty_from_absent(self):
        fields = discovery.fields(NATIVE, framed=True)
        self.assertTrue(all(fields[k] is True for k in discovery.SESSION))
        native = discovery.describe(NATIVE, framed=True)
        self.assertEqual(native["session"]["state"], "present_unverified")
        self.assertNotIn("PRIVATE", json.dumps(native))
        partial = discovery.describe(TRANSLATED + b"\\secid\\PRIVATE_ID\\seckey\\", framed=True)
        self.assertEqual(partial["session"], {"state": "partial", "present": ["secid"],
                                              "empty": ["seckey"], "missing": ["hostaddr"]})
        with self.assertRaises(ValueError):
            kino.public_listing(DIRECT + b"\\secid\\PRIVATE_ID", 3141)

    def test_protocol_word_as_a_value_is_not_a_protocol_field(self):
        data = discovery.INFO_RESPONSE + b"hostname\\protocol\\3145\\arbitrary"
        self.assertNotIn("protocol_fields", analyze.inspect_payload(data))
        duplicate = NATIVE + b"\\ProTocol\\3141"
        self.assertTrue(analyze.inspect_payload(duplicate)["invalid_info_fields"])
        self.assertNotIn("protocol_fields", analyze.inspect_payload(duplicate))

    def test_reject_ambiguous_malformed_or_wrong_lobby_fields(self):
        for data in (NATIVE + b"\\PROTOCOL\\3145", NATIVE + b"\\incomplete",
                     NATIVE + b"\\HostAddr\\PRIVATE", NATIVE + b"x" * 1024,
                     NATIVE.replace(b"3145", b"-1"), NATIVE.replace(b"xxx", b"yyy"),
                     NATIVE.replace(b"\\protocol\\3145", b""), NATIVE.replace(b"PRIVATE_NAME", b""),
                     NATIVE.replace(b"theater", b"other"), NATIVE.replace(b"zom\\hw", b"mp\\hw"),
                     NATIVE.replace(b"clients\\1", b"clients\\5"), NATIVE.replace(b"\\4\\game", b"\\0\\game"),
                     NATIVE.replace(b"\\4\\game", b"\\5\\game"), NATIVE.replace(b"PRIVATE_NAME", b"a\0b")):
            with self.assertRaises(ValueError):
                discovery.describe(data, framed=True)

    def test_full_duplex_independent_queries_and_redaction(self):
        trace = self.write([(2, C, B, SEARCH), (3, P, C, SEARCH), (4, C, P, NATIVE), (5, P, C, TRANSLATED)])
        report = session.read_capture(trace, DEVICE, HOST)
        self.assertFalse(report["compatibility_established"])
        self.assertEqual(report["comparison"], {"same_protocol_number": False, "same_capacity": True,
                                                "same_clients": True,
                                                "fields_only_on_ps5": ["hostaddr", "hw", "secid", "seckey"]})
        for private in ("PRIVATE", "T5ZR-local-test", C[0], P[0], "payload_b64", "sha256", "prefix_hex"):
            self.assertNotIn(private, json.dumps(report))

    def test_checked_broadcast_listings_are_observations_only(self):
        private = private_lobby.listing((P[0], 53816))  # Checksum contains a field separator.
        self.assertIn(b"\\", private[-2:])
        native = NATIVE[:-2] + discovery.lan_checksum(NATIVE[2:-2])
        limited = ("255.255.255.255", 17476)
        trace = self.write([(2, C, B, CHECKED_SEARCH), (3, P, limited, CHECKED_SEARCH),
                            (4, P, B, private), (5, C, limited, native)])
        report = session.read_capture(trace, DEVICE, HOST)
        for side in report["by_responder"].values():
            self.assertEqual(side["counts"], {"queries": 1, "listings": 1})
            listing = side["last_search_listing"]
            self.assertEqual(listing["route"], "broadcast")
            self.assertTrue(listing["lan_checksum_verified"])
            self.assertFalse(listing["reception_confirmed"])
        self.assertEqual(report["comparison"]["fields_only_on_ps5"], ["hw", "secid", "seckey"])
        self.assertFalse(report["compatibility_established"])
        for token in ("PRIVATE", "T5ZR-private", C[0], P[0], "payload_b64", "prefix_hex"):
            self.assertNotIn(token, json.dumps(report))

    def test_checked_odd_length_listing_decodes_on_both_routes(self):
        packet = kino.discovery_listing(DIRECT, 3141, console_discovery=True)
        self.assertEqual(len(packet), 137)
        for dst, route in ((B, "broadcast"), (C, "unicast")):
            with self.subTest(route=route):
                obs = session.Observation(DEVICE, HOST)
                obs.observe(0, C, B, CHECKED_SEARCH)
                obs.observe(100_000_000, P, dst, packet)
                result = obs.report(3_000_000_000)["by_responder"]["pc"]
                self.assertEqual(result["counts"], {"queries": 1, "listings": 1})
                self.assertEqual(result["last_search_listing"]["route"], route)
                self.assertEqual(result["last_search_listing"]["protocol"], 3145)

    def test_bad_broadcast_does_not_consume_checked_query_or_open_a_selection(self):
        packet = private_lobby.listing((P[0], 52000))
        damaged = packet[:-1] + bytes([packet[-1] ^ 1])
        self.obs.observe(1, C, B, CHECKED_SEARCH)
        self.obs.observe(2, P, B, damaged)
        self.obs.observe(3, P, B, packet[:-2])
        self.obs.observe(4, C, P, discovery.OOB + b"connectReq")
        pc = self.obs.report(5)["by_responder"]["pc"]
        self.assertIsNone(pc["last_search_listing"])
        self.assertTrue(pc["waiting"])
        self.assertFalse(pc["waiting_for_settings"])
        self.assertEqual(pc["counts"], {"queries": 1, "invalid_broadcast_checksum": 2})
        self.obs.observe(6, P, B, packet)
        self.assertEqual(self.obs.report(7)["by_responder"]["pc"]["counts"]["listings"], 1)

    def test_broadcast_requires_recent_checked_query_from_opposite_peer(self):
        packet = kino.discovery_listing(DIRECT, 3141, console_discovery=True)
        self.obs.observe(1, P, B, packet)
        self.obs.observe(2, C, B, SEARCH)  # Legacy shape with an invalid checksum.
        self.obs.observe(3, P, B, packet)
        self.obs.observe(4, C, B, CHECKED_SEARCH)
        self.obs.observe(5, C, B, packet)  # Same sender as the search.
        self.obs.observe(6, ("192.168.10.4", 17476), B, packet)
        self.obs.observe(7, P, B, DIRECT)
        self.obs.observe(8, P, B, discovery.OOB + b"disconnect")
        self.obs.observe(4 + session.WINDOW_NS, P, B, packet)
        report = self.obs.report(5 + session.WINDOW_NS)
        self.assertEqual(report["by_responder"]["pc"]["counts"],
                         {"queries": 2, "superseded": 1, "expired": 1})
        for side in report["by_responder"].values():
            self.assertIsNone(side["last_search_listing"])

    def test_broadcast_checksum_alone_does_not_replace_lobby_validation(self):
        self.obs.observe(1, C, B, CHECKED_SEARCH)
        for body in (kino.listing_variants(DIRECT, 3141)["framed_t5"],
                     TRANSLATED.replace(b"xxx", b"zzz"), TRANSLATED.replace(b"theater", b"other")):
            self.obs.observe(2, P, B, body + discovery.lan_checksum(body[2:]))
        pc = self.obs.report(3)["by_responder"]["pc"]
        self.assertTrue(pc["waiting"])
        self.assertIsNone(pc["last_search_listing"])
        self.assertEqual(pc["counts"], {"queries": 1, "invalid": 3})

    def test_only_match_selected_endpoints_and_correct_ports(self):
        third = ("192.168.10.4", 17476)
        for src, dst in ((third, C), (P, third), (P, B), (P, (C[0], 80)), ((P[0], 80), C)):
            self.obs.observe(2, src, dst, TRANSLATED)
        self.obs.observe(3, C, third, SEARCH)
        self.obs.observe(4, C, B, SEARCH)
        self.obs.observe(5, third, C, TRANSLATED)
        self.obs.observe(6, P, C, DIRECT)
        pc = self.obs.report(7)["by_responder"]["pc"]
        self.assertEqual(pc["counts"], {"queries": 1, "listings": 1})
        self.assertIsNone(pc["last_search_listing"]["protocol"])
        for address in (DEVICE.ip, DEVICE.network.network_address, DEVICE.network.broadcast_address,
                        ipaddress.IPv4Address("192.168.11.3")):
            with self.assertRaises(ValueError):
                session.Observation(DEVICE, address)

    def test_bad_reply_does_not_consume_request_and_duplicate_is_unpaired(self):
        self.obs.observe(1, C, B, SEARCH)
        self.obs.observe(2, P, C, TRANSLATED + b"\\broken")
        self.obs.observe(3, P, C, TRANSLATED)
        self.obs.observe(4, P, C, NATIVE)
        pc = self.obs.report(5)["by_responder"]["pc"]
        self.assertEqual(pc["counts"], {"queries": 1, "invalid": 1, "listings": 1, "unpaired": 1})
        self.assertEqual(pc["last_search_listing"]["protocol"], 3141)

    def test_expiry_retry_and_disconnect_invalidate_previous_search(self):
        self.obs.observe(0, C, B, SEARCH)
        self.obs.observe(1, C, B, SEARCH)
        self.obs.observe(2, P, C, discovery.OOB + b"disconnect")
        self.obs.observe(3, P, C, TRANSLATED)
        self.obs.observe(4, C, B, SEARCH)
        self.obs.observe(5 + session.WINDOW_NS, P, C, TRANSLATED)
        pc = self.obs.report(6 + session.WINDOW_NS)["by_responder"]["pc"]
        self.assertEqual(pc["counts"], {"queries": 3, "superseded": 1, "disconnects": 1,
                                        "expired": 1, "unpaired": 2})
        self.assertIsNone(pc["last_search_listing"])
        self.assertFalse(pc["waiting"])

    def test_followups_are_bounded_and_do_not_establish_a_join(self):
        self.obs.observe(1, C, B, SEARCH)
        self.obs.observe(2, P, C, TRANSLATED)
        self.obs.observe(3, C, P, b"PRIVATE")
        self.obs.observe(4, C, P, discovery.OOB + b"connectReq")
        self.obs.observe(5, C, B, SEARCH)
        report = self.obs.report(6)
        pc = report["by_responder"]["pc"]
        self.assertEqual(pc["followups"], {"other": 1, "direct_connect_request": 1, "repeat_search": 1})
        self.assertTrue(pc["waiting"])
        self.assertIsNone(pc["last_search_listing"])
        self.assertFalse(report["compatibility_established"])
        self.assertNotIn("PRIVATE", json.dumps(report))
        self.obs.observe(7, P, C, TRANSLATED)
        self.obs.observe(8 + session.WINDOW_NS, C, P, b"late")
        self.assertEqual(self.obs.report(9 + session.WINDOW_NS)["by_responder"]["pc"]["followups"]["other"], 1)

    def test_broadcast_only_trace_cannot_contain_a_direct_reply(self):
        header = {"hosts": [C[0]], "broadcast_prefix": 24}
        trace = self.write([(2, C, B, SEARCH)], header=header)
        report = session.read_capture(trace, DEVICE, HOST)
        self.assertTrue(report["broadcast_only"])
        self.assertIsNone(report["comparison"])
        for hdr, datagram in ((header, (2, P, C, TRANSLATED)), (header, (2, C, P, SEARCH)),
                              (header, (2, P, B, SEARCH)), ({**header, "broadcast_prefix": 25}, (2, C, B, SEARCH)),
                              ({"hosts": [P[0]]}, (2, C, B, SEARCH))):
            with self.assertRaises(ValueError):
                session.read_capture(self.write([datagram], header=hdr), DEVICE, HOST)

    def test_disconnect_after_listing_cannot_erase_the_reverse_control(self):
        self.obs.observe(1, P, B, SEARCH)
        self.obs.observe(2, C, P, NATIVE)
        self.obs.observe(3, C, B, SEARCH)
        self.obs.observe(4, P, C, TRANSLATED)
        self.obs.observe(5, C, P, discovery.OOB + b"disconnect")
        report = self.obs.report(6)
        self.assertEqual(report["by_responder"]["pc"]["followups"], {"direct_disconnect": 1})
        self.assertEqual(report["by_responder"]["ps5"]["counts"], {"queries": 1, "listings": 1})
        self.assertFalse(report["comparison"]["same_protocol_number"])

    def test_selection_and_settings_are_matched_independently_of_two_second_followup(self):
        reply = discovery.OOB + b'connectRes "zombie_theater" "zom" "PRIVATE"'
        self.obs.observe(1, C, B, SEARCH)
        self.obs.observe(2, P, C, TRANSLATED)
        now = 15_000_000_000
        self.obs.observe(now, C, P, discovery.OOB + b"connectReq")
        self.obs.observe(now + 1, (P[0], 28963), C, reply)
        self.obs.observe(now + 1, P, C, discovery.OOB + b"connectResponse PRIVATE")
        self.obs.observe(now + 2, P, C, reply)
        result = self.obs.report(now + 3)
        pc = result["by_responder"]["pc"]
        self.assertEqual(pc["followups"], {})
        self.assertEqual(pc["counts"]["settings_replies"], 1)
        self.assertNotIn("unmatched_settings", pc["counts"])
        self.assertEqual(pc["last_settings_shape"], "kino_zombies")
        self.assertFalse(pc["waiting_for_settings"])
        self.assertFalse(result["compatibility_established"])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_settings_after_timeout_or_disconnect_are_not_matched(self):
        self.obs.observe(1, C, B, SEARCH)
        self.obs.observe(2, P, C, TRANSLATED)
        self.obs.observe(3, C, P, discovery.OOB + b"connectReq")
        now = 3 + session.WINDOW_NS
        self.obs.observe(now, P, C, discovery.OOB + b"connectRes PRIVATE")
        self.obs.observe(now + 1, C, P, discovery.OOB + b"connectReq")
        self.obs.observe(now + 2, P, C, discovery.OOB + b"disconnect")
        self.obs.observe(now + 3, P, C, discovery.OOB + b"connectRes PRIVATE")
        pc = self.obs.report(now + 4)["by_responder"]["pc"]
        self.assertEqual(pc["counts"]["settings_timeout"], 1)
        self.assertEqual(pc["counts"]["settings_disconnects"], 1)
        self.assertEqual(pc["counts"]["unmatched_settings"], 2)
        self.assertIsNone(pc["last_settings_shape"])

    def test_incomplete_or_disordered_capture_fails_closed(self):
        packets = [(2, C, B, SEARCH), (3, P, C, TRANSLATED)]
        for summary in ({"timestamp_ns": 2}, {"packets": 1}, {"stop_reason": "interrupted"},
                        {"frames_examined": 1}, {"timestamp_ns": True}):
            with self.assertRaises(ValueError):
                session.read_capture(self.write(packets, summary=summary), DEVICE, HOST)
        with self.assertRaises(ValueError):
            session.read_capture(self.write(packets[::-1]), DEVICE, HOST)
        with self.assertRaises(ValueError):
            session.read_capture(self.write(packets, header={"timestamp_ns": 4}), DEVICE, HOST)

    def test_separate_recordings_never_pair_across_files(self):
        trial = self.write([(2, C, B, SEARCH), (3, P, C, TRANSLATED)])
        reference = self.write([(2, P, B, SEARCH), (3, C, P, NATIVE)], name="control.jsonl")
        args = ["--trace", str(trial), "--ps5", str(DEVICE), "--pc", str(HOST), "--reference", str(reference)]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(session.main(args), 0)
        self.assertFalse(json.loads(out.getvalue())["comparison"]["same_protocol_number"])
        self.assertNotIn("PRIVATE", out.getvalue())
        self.write([(2, C, B, SEARCH), (3, P, B, SEARCH)])
        self.write([(4, P, C, TRANSLATED), (5, C, P, NATIVE)], name="control.jsonl")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(session.main(args), 0)
        self.assertIsNone(json.loads(out.getvalue())["comparison"])

    def test_demo_runs_without_game_capture_or_network(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(session.main(["--demo"]), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["input"], "synthetic")
        self.assertEqual(result["hypothetical_direct_t5_request"]["phase"], "transport")
        self.assertNotIn("direct_requests_after_listing", result["by_responder"]["pc"]["counts"])
        self.assertEqual(result["pc_direct_bytes"], 133)
        self.assertEqual(result["pc_direct"]["protocol_source"], "log")
        self.assertEqual((result["t5_query_bytes"], result["pc_listing_bytes"]), (15, 135))
        self.assertFalse(result["compatibility_established"])
        self.assertNotIn("[omitted]", out.getvalue())

    def test_party_demo_uses_production_codecs_without_claiming_admission(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(session.main(["--party-demo"]), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["query_bytes"], {"console": 20, "pc": 16})
        self.assertEqual(result["route_bytes"], {"pc": 25, "console": 37})
        self.assertEqual(result["discovery_versions"], {"pc": 3141, "console": 3145})
        self.assertEqual((result["console_listing_bytes"], result["address_check_bytes"],
                          result["opaque_request_bytes"]), (260, 29, 16))
        for key in ("network_used", "session_translated", "compatibility_established"):
            self.assertFalse(result[key])
        for value in ("10.0.2.", "seckey", "secid", "BbBb", "AaAa", "hostaddr"):
            self.assertNotIn(value, out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            session.main(["--party-demo", "--pc", str(HOST)])

    def test_cli_errors_do_not_print_private_input(self):
        path = self.directory / "PRIVATE.jsonl"
        path.write_text("PRIVATE_data", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            session.main(["--trace", str(path), "--ps5", str(DEVICE), "--pc", str(HOST)])
        self.assertNotIn("PRIVATE", err.getvalue())


if __name__ == "__main__":
    unittest.main()
