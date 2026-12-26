"""Synthetic discovery only. No game, credentials, network or saved traffic."""
import json
import os
from select import select as system_select
import unittest
from unittest.mock import MagicMock, patch

from tools.lan_bridge import compat, discovery, private_lobby, publication


DEVICE = compat.lan_interface("192.168.10.2/24")
PC, DEBIAN = "192.168.10.3", "192.168.10.4"
CONSOLE = (str(DEVICE.ip), 17476)
HOST = (PC, 17476)
PARTY = (PC, 28964)
SSH = {"SSH_CONNECTION": f"{PC} 49168 {DEBIAN} 22"}


def checked(data):
    return data + discovery.lan_checksum(data[2:])


SEARCH = checked(discovery.FRAMED_GETINFO_PREFIX)
PUBLIC = (b"hostname\\PRIVATE_NAME\\mapname\\zombie_theater\\gametype\\zom"
          b"\\clients\\2\\com_maxclients\\4")
REPLY = checked(discovery.FRAMED_INFO_RESPONSE + b"challenge\\xxx\\protocol\\3145\\" + PUBLIC
                + b"\\hw\\10\\secid\\PRIVATE_ID\\seckey\\PRIVATE_K\\hostaddr\\PRIVATE_ADDR")
PLAIN = discovery.INFO_RESPONSE + PUBLIC
PARTY_BODY = (rb"challenge\xxx\protocol\3141\hostname\T5ZR-LAN\game\mods/t5zr_party"
              rb"\mapname\zombie_theater\gametype\zom\clients\2\com_maxclients\4"
              rb"\hostaddr\PRIVATE_ENDPOINT\secid\PRIVATE_ID\seckey\PRIVATE_KEY")
PARTY_REPLY = discovery.INFO_RESPONSE + b"\\" + PARTY_BODY + b"\n\x00"


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.obs = publication.Publication(CONSOLE[0], PC, 2)
        net = patch.object(publication.socket, "socket")
        self.addCleanup(net.stop)
        self.factory = net.start()
        self.sockets = [MagicMock() for _ in range(6)]
        for sock in self.sockets:
            sock.__enter__.return_value = sock
        self.factory.side_effect = self.sockets
        self.sock = self.sockets[0]
        self.probe = self.sockets[4]  # Active mode keeps the original four listeners.
        wait = patch.object(publication.select, "select", return_value=([self.sock], [], []))
        self.addCleanup(wait.stop)
        self.wait = wait.start()

    def test_only_accepted_peers_and_searches(self):
        for peer, data in [((PC, 17476), SEARCH), ((PC, 3074), REPLY),
                           ((DEBIAN, 17476), SEARCH), ((CONSOLE[0], 3074), SEARCH),
                           (CONSOLE, SEARCH[:-1] + bytes([SEARCH[-1] ^ 1]))]:
            self.obs.observe(1, peer, data)
        result = self.obs.report(5)
        self.assertEqual(result["status"], "no_valid_search")
        self.assertEqual(result["counts"], {"invalid_search": 1, "host_search": 1,
                                            "host_other_port": 1, "unpaired": 1})
        self.assertNotIn(PC, json.dumps(result))

    def test_age_quiet_and_unfinished(self):
        self.obs.observe(0, CONSOLE, SEARCH)
        self.assertEqual(self.obs.report(1)["status"], "incomplete")
        self.assertEqual(self.obs.report(2)["status"], "no_host_broadcast_observed")
        self.obs.observe(2, HOST, REPLY)
        self.assertEqual(self.obs.report(2)["status"], "no_matching_listing")
        self.assertEqual(self.obs.counts["unpaired"], 1)
        self.assertEqual(self.obs.report(5)["outside_search"][0]["reason"], "outside_window")

    def test_native_pc_party_is_separate_from_console_replies(self):
        self.obs.observe(0, PARTY, PARTY_REPLY.replace(b"clients\\2", b"clients\\1"), 28964)
        first = self.obs.report(1)
        self.assertEqual(first["status"], "no_valid_search")
        self.assertFalse(first["native_party"]["matches_occupancy"])
        self.obs.observe(1, CONSOLE, SEARCH)
        self.obs.observe(1.05, PARTY, PARTY_REPLY, 28964, limited=True)
        self.obs.observe(1.06, PARTY, PARTY_REPLY, 17476)
        result = self.obs.report(4)
        self.assertEqual(result["status"], "no_matching_listing")
        self.assertEqual(result["counts"], {"searches": 1, "native_party": 3})
        self.assertEqual(result["paths"]["native_party_subnet_28964"], 1)
        self.assertEqual(result["paths"]["native_party_limited_28964"], 1)
        self.assertEqual(result["native_party"], {
            "kind": "native_party", "protocol": 3141, "envelope": "direct", "clients": 2, "capacity": 4,
            "matches_occupancy": True, "session_fields": "present_unverified", "all_reference_fields": False})
        self.assertIsNone(result["listing"])
        self.assertFalse(result["latest_reference_shape"])
        self.assertFalse(result["latest_search_answered"])
        self.obs.observe(5, CONSOLE, SEARCH)
        self.obs.observe(5.1, HOST, REPLY)
        self.obs.observe(5.2, PARTY, PARTY_REPLY, 28964)
        result = self.obs.report(8)
        self.assertEqual(result["status"], "kino_reply_observed")
        self.assertEqual(result["listing"]["protocol"], 3145)
        self.assertTrue(result["latest_reference_shape"])
        for token in ("PRIVATE", "T5ZR-LAN", "t5zr_party"):
            self.assertNotIn(token, repr(vars(self.obs)))
            self.assertNotIn(token, json.dumps(result))
        self.assertNotIn(PC, json.dumps(result))

    def test_native_pc_profile_requires_exact_source_and_public_shape(self):
        for source in ((DEBIAN, 28964), (PC, 28965), (PC, 28960), HOST):
            self.obs.observe(0, source, PARTY_REPLY, 28964)
        self.assertNotIn("native_party", self.obs.report(3))
        for old, new in ((b"T5ZR-LAN", b"T5ZR-private"), (b"T5ZR-LAN", b"T5ZR-lan"),
                         (rb"\game\mods/t5zr_party", b""), (b"t5zr_party", b"other"),
                         (b"3141", b"3145"), (b"xxx", b"other"), (rb"challenge\xxx" + b"\\", b""),
                         (b"zombie_theater", b"frontend"), (rb"gametype\zom", rb"gametype\cmp"),
                         (rb"clients\2", rb"clients\0"), (rb"com_maxclients\4", rb"com_maxclients\3"),
                         (b"PRIVATE_ID", b""), (b"PRIVATE_KEY", b""), (rb"\hostaddr\PRIVATE_ENDPOINT", b"")):
            with self.subTest(field=old):
                reply = publication.describe_reply(PARTY_REPLY.replace(old, new), 2, party_source=True)
                self.assertEqual(reply, {"kind": "diagnostic"})
        for data in (checked(discovery.FRAMED_INFO_RESPONSE + PARTY_BODY),
                     private_lobby.listing((PC, 3074), lan_host=True)):
            self.assertEqual(publication.describe_reply(data, 2, party_source=True), {"kind": "diagnostic"})

    def test_pc_normalization_rejects_malformed_and_oversized_packets(self):
        prefix = discovery.INFO_RESPONSE
        plain = prefix + PARTY_BODY
        for separator in (b"", b"\\"):
            for ending in (b"", b"\n", b"\x00", b"\n\x00"):
                packet = prefix + separator + PARTY_BODY + ending
                self.assertEqual(publication.describe_reply(packet, 2, party_source=True)["kind"], "native_party")
        for packet in (prefix + b"\\\\" + PARTY_BODY, plain + b"\x00\n", plain + b"\n\n",
                       plain + b"\r\n", plain + b"\x00\x00", plain + b"\nPRIVATE", plain + rb"\clients\2",
                       plain.ljust(1024, b"A") + b"\x00"):
            self.assertEqual(publication.describe_reply(packet, 2, party_source=True), {"kind": "other_listing"})
        self.assertEqual(publication.describe_reply(REPLY + b"\n", 2, party_source=True), {"kind": "bad_checksum"})

    def test_party_port_never_qualifies_as_a_console_route(self):
        self.obs.observe(1, CONSOLE, SEARCH)
        self.obs.observe(1.05, PARTY, REPLY)
        self.obs.observe(1.10, HOST, REPLY, 28964)
        result = self.obs.report(4)
        self.assertEqual(result["status"], "no_matching_listing")
        self.assertEqual(result["counts"], {"searches": 1, "unpaired": 2})
        self.assertFalse(result["latest_search_answered"])
        self.assertNotIn("native_party", result)
        self.obs.observe(5, PARTY, private_lobby.listing((PC, 3074), lan_host=True), 28964)
        self.assertEqual(self.obs.report(6)["status"], "diagnostic_present")

    def test_public_pc_queries_from_temporary_ports_never_open_a_console_window(self):
        transient = (PC, 55123)
        self.obs.observe(1, transient, discovery.T5_QUERY, 28960)
        self.obs.observe(1, transient, discovery.OOB + b"getinfo PRIVATE", limited=True)
        self.obs.observe(1, transient, discovery.OOB + b"getStatus\n", 28960, limited=True)
        self.obs.observe(1, transient, SEARCH)
        self.obs.observe(1, transient, SEARCH[:-1] + bytes([SEARCH[-1] ^ 1]))
        self.obs.observe(1, (DEBIAN, 28960), discovery.T5_QUERY)
        self.obs.observe(1, transient, discovery.OOB + b"getinfo PRIVATE extra")
        self.obs.observe(1.1, HOST, REPLY)
        result = self.obs.report(5)
        self.assertEqual(result["status"], "no_valid_search")
        self.assertIsNone(self.obs.first)
        self.assertEqual(result["counts"]["host_search"], 4)
        self.assertEqual(result["counts"]["invalid_host_search"], 1)
        self.assertEqual(result["paths"], {"host_t5_subnet_28960": 1, "host_getinfo_limited_17476": 1,
                                           "host_getstatus_limited_28960": 1, "host_framed_subnet_17476": 1,
                                           "kino_subnet_17476": 1})
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("55123", json.dumps(result))

    def test_repeated_search_does_not_erase_match_or_publish_data(self):
        self.obs.observe(1, CONSOLE, SEARCH)
        self.obs.observe(1.05, HOST, REPLY)
        self.assertTrue(self.obs.report(1.06)["latest_reference_shape"])
        self.obs.observe(1.10, CONSOLE, SEARCH)
        self.assertEqual(self.obs.report(2)["status"], "incomplete")
        result = self.obs.report(5)
        self.assertFalse(result["latest_reference_shape"])
        self.assertFalse(result["latest_search_answered"])
        self.assertEqual(result["status"], "kino_reply_observed")
        self.assertEqual(result["counts"], {"searches": 2, "paired": 1})
        self.assertEqual(result["listing"]["session_fields"], "present_unverified")
        self.assertTrue(result["listing"]["all_reference_fields"])
        self.assertTrue(result["listing"]["matches_occupancy"])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("PRIVATE", repr(vars(self.obs)))

    def test_formation_and_pc_channel_are_not_replies_to_the_play(self):
        first = checked(REPLY[:-2].replace(b"clients\\2", b"clients\\1"))
        self.obs.observe(0, HOST, first)
        self.obs.observe(0.1, HOST, first)
        self.obs.observe(0.3, HOST, REPLY)
        self.obs.observe(2, CONSOLE, SEARCH, 28960)
        self.assertEqual(self.obs.report(3)["status"], "no_valid_search")
        self.obs.observe(3, CONSOLE, SEARCH)
        self.obs.observe(3.1, (PC, 28960), REPLY, 28960, limited=True)
        self.obs.observe(3.15, (PC, 55555), REPLY, limited=True)
        self.assertFalse(self.obs.report(6)["latest_reference_shape"])
        self.obs.observe(3.2, HOST, REPLY, limited=True)
        result = self.obs.report(6)
        self.assertTrue(result["latest_reference_shape"])
        self.assertEqual(result["counts"]["paired"], 1)
        self.assertEqual(result["paths"]["kino_limited_28960"], 1)
        samples = result["outside_search"]
        self.assertEqual([x["listing"]["clients"] for x in samples], [1, 2, 2, 2])
        self.assertEqual([x["reason"] for x in samples],
                         ["before_search", "before_search", "pc_channel", "unknown_source_port"])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("55555", json.dumps(result))
        self.assertNotIn("PRIVATE", repr(vars(self.obs)))

    def test_bounded_unsolicited_listings_and_no_positive_from_unrelated_shape(self):
        for index in range(22):
            self.obs.observe(index, HOST, REPLY, limited=bool(index % 2))
        report = self.obs.report(23)
        self.assertEqual(len(report["outside_search"]), 8)
        self.assertEqual(report["counts"]["omitted_samples"], 14)
        for payload in (PLAIN, checked(REPLY[:-2].replace(b"3145", b"3141")),
                        checked(REPLY[:-2].replace(b"clients\\2", b"clients\\3")),
                        checked(REPLY[:-2].replace(b"PRIVATE_ID", b""))):
            obs = publication.Publication(CONSOLE[0], PC, 2)
            obs.observe(0, CONSOLE, SEARCH)
            obs.observe(0.1, HOST, payload)
            self.assertFalse(obs.report(3)["latest_reference_shape"])

    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_pc_search_is_passive_and_separate_from_console_and_listings(self, verify, ready):
        interface = compat.lan_interface(PC + "/24")
        for bad in [DEVICE, DEBIAN + "/24", "127.0.0.3/24", PC + "/23", "8.8.8.8/24"]:
            with self.assertRaises(ValueError):
                publication.observe_pc(bad)
        self.factory.assert_not_called()
        self.wait.side_effect = [([self.sock], [], [])] * 2 + [([self.sockets[4]], [], []), ([], [], [])]
        self.sock.recvfrom.side_effect = [(SEARCH, CONSOLE), (REPLY, HOST)]
        self.sockets[4].recvfrom.return_value = (discovery.T5_QUERY, (PC, 42424))
        report = publication.observe_pc(interface)
        verify.assert_called_once()
        ready.assert_called_once()
        self.assertEqual(report["mode"], "pc_search")
        self.assertFalse(report["compatibility_established"])
        self.assertEqual(report["broadcast"], {"status": "pc_search_observed", "counts": {"host_search": 1},
                                              "paths": {"host_t5_limited_28960": 1}})
        self.assertLessEqual(self.wait.call_args.args[-1], 40)
        self.assertEqual(self.factory.call_count, 6)
        for sock in self.sockets:
            sock.send.assert_not_called()
            sock.sendto.assert_not_called()

    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_pc_only_observes_party_without_inventing_a_search(self, verify, ready):
        listener = self.sockets[5]
        self.wait.side_effect = [([listener], [], []), ([], [], [])]
        listener.recvfrom.return_value = (PARTY_REPLY, PARTY)
        report = publication.observe_pc(compat.lan_interface(PC + "/24"))
        listener.bind.assert_called_once_with(("255.255.255.255", 28964))
        self.assertFalse(report["compatibility_established"])
        broadcast = report["broadcast"]
        self.assertEqual(broadcast["status"], "pc_party_observed")
        self.assertEqual(broadcast["counts"], {"native_party": 1})
        self.assertIsNone(broadcast["native_party"]["matches_occupancy"])
        self.assertNotIn("PRIVATE", json.dumps(report))
        for sock in self.sockets:
            sock.send.assert_not_called()
            sock.sendto.assert_not_called()

    def test_numbered_query_is_distinct_and_never_arms_ps5_pairing(self):
        numbered = discovery.OOB + b"2getinfo xxx"
        for obs in (self.obs, publication.Publication(None, PC, None)):
            obs.observe(0, (PC, 52117), numbered, 28960, limited=True)
            obs.observe(1, CONSOLE, numbered)
            self.assertIsNone(obs.first)
            self.assertEqual(obs.counts["host_search"], 1)
            self.assertEqual(obs.paths, {"host_numbered_getinfo_limited_28960": 1})

    def test_unclassified_broadcast_is_neither_silence_nor_a_valid_query(self):
        obs = publication.Publication(None, PC, None)
        obs.observe(0, HOST, REPLY)
        obs.observe(0, HOST, PLAIN)
        obs.observe(0, CONSOLE, b"PRIVATE")
        self.assertEqual(obs.report(1)["status"], "no_pc_search_observed")
        obs.observe(1, HOST, discovery.OOB + b"2getinfo xxx PRIVATE")
        obs.observe(2, HOST, b"PRIVATE", 28960, limited=True)
        report = obs.report(3)
        self.assertEqual(report["status"], "unclassified_pc_broadcast")
        self.assertEqual(report["paths"], {"host_other_oob_subnet_17476": 1,
                                           "host_unclassified_limited_28960": 1})
        self.assertNotIn("host_search", report["counts"])
        self.assertNotIn("PRIVATE", repr(vars(obs)))
        self.assertNotIn(PC, json.dumps(report))
        obs.observe(4, HOST, discovery.T5_QUERY)
        self.assertEqual(obs.report(5)["status"], "pc_search_observed")
        self.assertEqual(obs.report(5, limited=True)["status"], "traffic_limit")

    def test_gateway_cannot_count_as_native(self):
        for direct in (True, False):
            obs = publication.Publication(CONSOLE[0], PC, 2)
            obs.observe(0, CONSOLE, SEARCH)
            data = private_lobby.listing((PC, 3074), direct=direct, players=2)
            obs.observe(0.1, HOST, data)
            obs.observe(0.2, HOST, REPLY)
            report = obs.report(2)
            self.assertEqual(report["status"], "diagnostic_present")
            self.assertIsNone(report["listing"])
        self.assertEqual(publication.describe_reply(PLAIN.replace(b"PRIVATE_NAME", b"T5ZR-local-test"), 2),
                         {"kind": "diagnostic"})

    def test_conflicting_replies_to_the_same_search_are_ambiguous(self):
        self.obs.observe(1, CONSOLE, SEARCH)
        self.obs.observe(1.05, HOST, REPLY)
        self.obs.observe(1.10, HOST, PLAIN)
        self.assertEqual(self.obs.report(5)["status"], "mixed_replies")
        self.assertIsNone(self.obs.report(5)["listing"])

    def test_bad_reply_does_not_hide_valid_pc_reply(self):
        self.obs.observe(0.01, CONSOLE, SEARCH)
        self.obs.observe(0.05, HOST, REPLY[:-1] + bytes([REPLY[-1] ^ 1]))
        self.obs.observe(0.1, (PC, 28960), PLAIN)
        result = self.obs.report(3)
        self.assertEqual(result["counts"]["bad_checksum"], 1)
        self.assertEqual(result["listing"]["envelope"], "direct")
        self.assertIsNone(result["listing"]["protocol"])
        self.assertEqual(result["listing"]["session_fields"], "absent")
        self.assertFalse(publication.describe_reply(REPLY, 1)["matches_occupancy"])
        self.obs.observe(4, CONSOLE, SEARCH)
        self.obs.observe(4.01, HOST, REPLY)
        self.assertEqual(self.obs.report(7)["status"], "mixed_replies")
        self.assertIsNone(self.obs.report(7)["listing"])

    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_default_is_silent_and_bound_to_broadcasts_only(self, verify, ready):
        self.wait.side_effect = [([self.sock], [], []), ([self.sockets[3]], [], []), ([], [], [])]
        self.sock.recvfrom.return_value = (SEARCH, CONSOLE)
        self.sockets[3].recvfrom.return_value = (REPLY, HOST)
        with patch.object(publication.time, "monotonic", side_effect=[0, 0, 1, 1, 1.5, 1.5, 12]):
            report = publication.run(DEVICE, PC, 2)
        verify.assert_called_once()
        ready.assert_called_once()
        self.assertEqual(self.factory.call_count, 6)
        for sock, target in zip(self.sockets, [(host, port) for host in ("192.168.10.255", "255.255.255.255")
                                               for port in (17476, 28960, 28964)]):
            sock.bind.assert_called_once_with(target)
            sock.send.assert_not_called()
            sock.sendto.assert_not_called()
            sock.__exit__.assert_called_once()
        self.assertEqual(report["broadcast"]["paths"], {"search_subnet_17476": 1, "kino_limited_17476": 1})
        self.assertEqual(report["broadcast"]["status"], "kino_reply_observed")
        self.assertNotIn("host_query", report)
        self.assertFalse(report["compatibility_established"])

    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_active_check_is_a_single_separate_query_to_the_ssh_client(self, verify, ready):
        self.wait.return_value = ([], [], [])
        self.probe.recv.return_value = PLAIN
        result = publication.run(DEVICE, PC, 2, True)
        self.assertEqual(self.factory.call_count, 5)
        self.assertEqual(verify.call_count, 2)
        self.assertEqual([sock.bind.call_args.args[0][1] for sock in self.sockets[:4]], [17476, 28960] * 2)
        self.probe.connect.assert_called_once_with((PC, 28960))
        self.probe.send.assert_called_once_with(discovery.T5_QUERY)
        self.probe.sendto.assert_not_called()
        self.assertEqual(result["broadcast"]["status"], "no_valid_search")
        self.assertEqual(result["host_query"]["kind"], "kino")
        self.assertNotIn("PRIVATE", json.dumps(result))

    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_traffic_limit_blocks_followup(self, verify, ready):
        self.sock.recvfrom.return_value = (b"unknown", (DEBIAN, 2345))
        result = publication.run(DEVICE, PC, 2, True)
        self.assertEqual(result["broadcast"]["status"], "traffic_limit")
        self.sock.send.assert_not_called()

    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_control_hangup_closes_all_sockets_before_processing_ready_traffic(self, verify, ready):
        self.wait.return_value = ([self.sock, publication.sys.stdin], [], [])
        with self.assertRaises(EOFError):
            publication.run(DEVICE, PC, 2, True)
        self.assertIn(publication.sys.stdin, self.wait.call_args.args[0])
        verify.assert_called_once()
        self.assertEqual(self.factory.call_count, 4)
        for sock in self.sockets[:4]:
            sock.recvfrom.assert_not_called()
            sock.__exit__.assert_called_once()
        self.probe.send.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "Windows select cannot monitor pipes")
    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_idle_formation_stops_on_real_control_pipe_eof(self, verify, ready):
        # Keep each simulated receiver silent. Only the SSH control pipe reaches EOF.
        for sock in self.sockets:
            reader, writer = os.pipe()
            self.addCleanup(os.close, reader)
            self.addCleanup(os.close, writer)
            sock.fileno.return_value = reader

        def bounded_select(readers, writers, errors, timeout):
            return system_select(readers, writers, errors, min(timeout, 1.0))

        self.wait.side_effect = bounded_select
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd) as control, os.fdopen(write_fd, "w") as launcher:
            ready.side_effect = launcher.close
            with patch.object(publication.sys, "stdin", control), self.assertRaises(EOFError):
                publication.run(DEVICE, PC, 2, formation=True)
            self.assertTrue(launcher.closed)
            self.assertEqual(control.read(), "")
        verify.assert_called_once()
        ready.assert_called_once()
        self.wait.assert_called_once()
        self.assertEqual(self.factory.call_count, 6)
        for sock in self.sockets:
            sock.recvfrom.assert_not_called()
            sock.__exit__.assert_called_once()
        self.probe.send.assert_not_called()

    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_existing_bridge_blocks_optional_query(self, verify, ready):
        listing = private_lobby.listing((PC, 3074), players=2)
        self.wait.side_effect = [([self.sock], [], [])] * 2 + [([], [], [])]
        self.sock.recvfrom.side_effect = [(SEARCH, CONSOLE), (listing, HOST)]
        result = publication.run(DEVICE, PC, 2, True)
        self.assertEqual(result["broadcast"]["status"], "diagnostic_present")
        self.assertNotIn("host_query", result)
        self.sock.send.assert_not_called()

    def test_unreachable_and_timeout_are_not_listings(self):
        for sock, (error, kind) in zip(self.sockets, [(TimeoutError, "timeout"),
                                                    (ConnectionRefusedError, "port_unreachable")]):
            sock.recv.side_effect = error
            self.assertEqual(publication.query_host(PC, DEBIAN, 2), {"kind": kind})
            sock.send.assert_called_once_with(discovery.T5_QUERY)

    @patch.dict(os.environ, SSH)
    @patch.object(private_lobby, "notify_ready")
    @patch.object(private_lobby, "verify_client")
    def test_formation_uses_longer_wait_but_no_unicast(self, verify, ready):
        for players, ask in [(1, False), (2, True), (3, False)]:
            with self.assertRaises(ValueError):
                publication.run(DEVICE, PC, players, ask, formation=True)
        self.factory.assert_not_called()
        self.wait.return_value = ([], [], [])
        report = publication.run(DEVICE, PC, 2, formation=True)
        self.assertTrue(report["formation"])
        self.assertGreater(self.wait.call_args.args[-1], 170)
        self.assertEqual(report["broadcast"]["status"], "no_valid_search")
        self.assertEqual(self.factory.call_count, 6)
        self.assertNotIn("host_query", report)

    @patch.dict(os.environ, SSH)
    def test_refuse_unrelated_host_or_impossible_occupancy_before_opening_socket(self):
        for ip, count in [(DEBIAN, 2), ("192.168.10.8", 2), (PC, 4), (PC, 0)]:
            with self.assertRaises(ValueError):
                publication.run(DEVICE, ip, count, True)
        self.factory.assert_not_called()
