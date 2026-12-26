"""In-memory checks on two synthetic endpoints, without a game or network."""

import unittest
from ipaddress import IPv4Address
from unittest.mock import MagicMock, patch

from tools.lan_bridge import private_lobby
from tools.lan_bridge.party_link import PartyLink, outcome


CLIENT = ("10.0.2.7", 3074)
ENDPOINT = ("10.0.2.8", 51000)
START = b"\x01\x02" + bytes(14)


def probe(client=CLIENT, endpoint=ENDPOINT):
    pair = b"".join(IPv4Address(ip).packed + port.to_bytes(2, "little")
                    for ip, port in (client, endpoint))
    return b"\x0d\x02\x00" + bytes(14) + pair


class PartyLinkTests(unittest.TestCase):
    def setUp(self):
        self.link = PartyLink(CLIENT, ENDPOINT)

    def test_receiving_check_does_not_count_as_sending(self):
        self.assertEqual(self.link.receive(probe(), CLIENT, 0), ("address", b"\x0c" + probe()[1:]))
        for i in range(6):
            self.assertEqual(self.link.receive(START, CLIENT, i), (None, None))
        self.assertEqual(self.link.summary(), {"session_before_address": 6})
        self.link.sent_address(6)
        action, data = self.link.receive(START, CLIENT, 7)
        self.assertEqual(action, "session")
        self.assertIs(data, START)

    def test_prior_address_does_not_enable_a_new_attempt(self):
        self.link.receive(probe(), CLIENT, 0)
        self.link.sent_address(0)
        next_link = PartyLink(CLIENT, (ENDPOINT[0], 51001))
        self.assertEqual(next_link.receive(probe(), CLIENT, 1), (None, None))
        self.assertEqual(next_link.receive(START, CLIENT, 2), (None, None))
        self.assertEqual(next_link.summary(), {"address_mismatch": 1, "session_before_address": 1})

    def test_categories_do_not_reveal_data_or_accept_other_peers(self):
        other = ("10.0.2.9", CLIENT[1])
        for packet, source in ((probe(), other), (START, (CLIENT[0], 8888)),
                               (probe(client=other), CLIENT), (b"private", CLIENT)):
            self.assertEqual(self.link.receive(packet, source, 0), (None, None))
        self.assertEqual(self.link.summary(), {"address_mismatch": 1,
                                              "unexpected_client_port": 1, "unclassified": 1})

    def test_throttle_and_budget_apply_to_confirmations_only(self):
        for i in range(6):
            self.assertEqual(self.link.receive(probe(), CLIENT, i)[0], "address")
            self.link.sent_address(i)
            self.assertEqual(self.link.receive(probe(), CLIENT, i + .1), (None, None))
        self.assertEqual(self.link.receive(probe(), CLIENT, 60), (None, None))
        self.assertEqual(self.link.summary(), {"address_sent": 6, "address_limited": 7})
        self.assertEqual(self.link.receive(START, CLIENT, 61), ("session", START))

    def replay(self, packets):
        sock = MagicMock()
        sock.getsockname.return_value = ENDPOINT
        sock.recvfrom.side_effect = packets
        with patch.object(private_lobby.time, "monotonic", return_value=0), \
                patch.object(private_lobby.select, "select",
                             side_effect=[([sock], [], [])] * len(packets) + [([], [], [])]):
            report = private_lobby.relay_session(sock, CLIENT, START, 15, headers=True,
                                                 local_interface=True, owner_check=lambda: None)
        sock.sendto.assert_called_once_with(START, (ENDPOINT[0], 3074))
        return outcome(report)

    def test_silence_unexpected_port_and_rejection_are_distinct(self):
        host = (ENDPOINT[0], 3074)
        rejected = b"\x05\x02" + bytes(5) + b"PRIVATE!"
        for packets, expected in (
            ([], "no_host_reply_observed"),
            ([(rejected, (host[0], 3075))], "other_port_only"),
            ([(rejected, host)], "bad_security_id"),
            ([(b"PRIVATE!", host)], "first_reply_not_forwarded"),
            ([(b"\xff\xff\xff\xffdisconnect", host)], "host_disconnect"),
        ):
            with self.subTest(stage=expected):
                result = self.replay(packets)
                self.assertEqual(result["stage"], expected)
                self.assertEqual(result["to_console"], [])
                self.assertNotIn("PRIVATE", str(result))
                if expected == "bad_security_id":
                    self.assertEqual(result["bad_security_id"], {"forwarded": 0, "not_forwarded": 1})
                else:
                    self.assertNotIn("bad_security_id", result)

    def test_only_count_explicit_host_rejections_in_forwarded_summary(self):
        # Sanitized rows only. A matching length or a repeated reply is not a status.
        request = {"direction": "to_pc", "size": 189, "header": "0302", "same_as_previous": True}
        reply = {"direction": "to_console", "size": 15, "header": "0502", "same_as_previous": True}
        report = {"stop": "duration", "to_pc": [16] + [189] * 6, "to_console": [38] + [15] * 6,
                  "transport": {"first_reply_rejected": 0, "host_received": 7},
                  "headers": [{"direction": "to_pc", "size": 16, "header": "0102"},
                              {"direction": "to_console", "size": 38, "header": "0202"}]
                             + [request, reply] * 6}
        report["headers"][2] = dict(request, session_error="bad_security_id")
        report["headers"][3] = dict(reply, session_error="unknown")
        self.assertEqual(outcome(report)["stage"], "repeated_pair")
        self.assertNotIn("bad_security_id", outcome(report))
        for i in range(3, len(report["headers"]), 2):
            report["headers"][i] = dict(reply, session_error="bad_security_id")
            result = outcome(report)
            self.assertEqual(result["stage"], "bad_security_id")
            self.assertEqual(result["bad_security_id"], {"forwarded": (i - 1) // 2, "not_forwarded": 0})
            self.assertNotIn("headers", result)

    def test_no_reply_counts_retries_and_late_checks_separately(self):
        result = self.replay([(START, CLIENT), (probe(), CLIENT), (b"other", CLIENT)])
        self.assertEqual(result["stage"], "no_host_reply_observed")
        self.assertEqual(result["to_pc"], [16])
        self.assertEqual(result["late_address_checks"], 1)
        self.assertEqual(result["transport"]["initial_retries"], 1)
        self.assertEqual(result["transport"]["other_before_reply"], 1)

    @patch.object(private_lobby.time, "monotonic", return_value=0)
    @patch.object(private_lobby.select, "select")
    @patch.object(private_lobby.socket, "socket")
    def test_only_real_matching_retries_are_relayed_before_first_reply(self, socket, select, clock):
        channel = socket.return_value.__enter__.return_value
        endpoint = MagicMock()
        other = ("10.0.2.9", CLIENT[1])
        inputs = [(START, other), (START[:-1] + b"x", CLIENT), (probe(), CLIENT)] + [(START, CLIENT)] * 7
        endpoint.recvfrom.side_effect = inputs
        select.side_effect = [([endpoint], [], [])] * len(inputs) + [([channel], [], []), ([], [], [])]
        reply = b"\x02\x02" + bytes(36)
        channel.recvfrom.return_value = reply, ("127.0.0.1", 3074)
        report = private_lobby.relay_session(endpoint, CLIENT, START, 15, owner_check=MagicMock(),
                                              allow_retries=True, headers=True)
        channel.connect.assert_not_called()
        channel.bind.assert_called_once_with(("127.0.0.1", 0))
        self.assertEqual([x.args for x in channel.sendto.call_args_list], [(START, ("127.0.0.1", 3074))] * 6)
        self.assertEqual(report["transport"]["forwarded_retries"], 5)
        self.assertEqual(report["transport"]["initial_retries"], 7)
        self.assertEqual(report["transport"]["other_before_reply"], 1)
        self.assertEqual(report["late_address_checks"], 1)
        endpoint.sendto.assert_called_once_with(reply, CLIENT)
        self.assertEqual(outcome(report)["stage"], "host_replied")

    def test_no_retries_on_unchecked_or_network_paths(self):
        for opts in ({}, {"owner_check": MagicMock(), "local_interface": True}):
            with self.assertRaises(ValueError):
                private_lobby.relay_session(MagicMock(), CLIENT, START, 15, headers=True,
                                            allow_retries=True, **opts)

    @patch.object(private_lobby.time, "monotonic", return_value=0)
    @patch.object(private_lobby.select, "select")
    @patch.object(private_lobby.socket, "socket")
    def test_loopback_and_announced_socket_have_separate_counters(self, socket, select, clock):
        channel = socket.return_value.__enter__.return_value
        endpoint = MagicMock()
        endpoint.getsockname.return_value = ENDPOINT
        plausible = b"\x02\x02" + bytes(36)
        for stage, local, lan, expected, on_lan in (
            ("other_port_only", [(plausible, ("127.0.0.1", p)) for p in (28964, 3075, 3075, 3173, 3174, 49100)],
             [], {"28964": 1, "3075": 2, "3173": 1, "other": 2}, {}),
            ("lan_socket_only", [], [(plausible, (ENDPOINT[0], 3074))], {}, {"3074": 1}),
            ("no_host_reply_observed", [(plausible, ("127.0.0.2", 3074))],
             [(plausible, ("10.0.2.9", 3074))], {}, {}),
            ("local_udp_error", [ConnectionResetError()], [], {}, {}),
        ):
            with self.subTest(stage=stage):
                channel.reset_mock()
                channel.recvfrom.side_effect = local
                endpoint.recvfrom.side_effect = lan
                select.side_effect = ([([channel], [], [])] * len(local)
                                      + [([endpoint], [], [])] * len(lan) + [([], [], [])])
                report = private_lobby.relay_session(endpoint, CLIENT, START, 15, headers=True,
                                                      owner_check=lambda: None, allow_retries=True)
                self.assertEqual(outcome(report)["stage"], stage)
                self.assertEqual(report["transport"]["other_ports"], expected)
                self.assertEqual(report["transport"]["lan_returns"], on_lan)
                self.assertEqual(report["transport"]["host_received"], 0)
                self.assertEqual(report["to_console"], [])
                channel.sendto.assert_called_once_with(START, ("127.0.0.1", 3074))
                endpoint.sendto.assert_not_called()
                self.assertNotIn("49100", str(report))
