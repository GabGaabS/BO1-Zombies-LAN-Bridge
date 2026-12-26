"""Synthetic, byte-for-byte contract for the two directions of LAN discovery."""

import base64
import json
import unittest
from unittest.mock import patch

from tools.lan_bridge import discovery, party_codec


HOST = "192.168.22.23"
QUERY = bytes.fromhex("0004 ffffffff 32676574696e666f 20 787878 ff55")
PC_HEADER = b"\xff\xff\xff\xffinfoResponse\n"
IP = bytes((192, 168, 22, 23))
NATIVE = IP + b"\x02\x0c" + bytes(12) + b"\x7f\x00\x00\x01\x02\x0c\x01"
PUBLIC = (b"\x04\x00" + PC_HEADER + rb"\challenge\xxx\protocol\3145\hostname\T5ZR-LAN"
          rb"\mapname\zombie_theater\clients\1\com_maxclients\4\gametype\zom\hw\1")
INVITE = b"\\seckey\\" + b"Bb" * 16 + b"\\secid\\" + b"Aa" * 8 + b"\\hostaddr\\"
UNUSED = b"\x00\xff\x00\xff\x00\x00"
EXTERNAL = bytes((203, 0, 113, 42)) + (48201).to_bytes(2, "little")
CONNECTED = IP + (3074).to_bytes(2, "little") + UNUSED * 2 + EXTERNAL + b"\x01"
FRIENDS = PUBLIC.replace(b"T5ZR-LAN", b"T5ZR-Amis").replace(rb"\clients\1", rb"\clients\2")


def fixture(**changes):
    # Deliberately different order and an extra field that must stay on the PC.
    values = dict(game=b"mods/t5zr_party", protocol=b"3141", clients=b"1",
                  hostname=b"T5ZR-LAN", mapname=b"zombie_theater", challenge=b"xxx",
                  com_maxclients=b"4", gametype=b"zom", hw=b"1", extra=b"PRIVATE",
                  hostaddr=base64.b64encode(NATIVE), secid=b"Aa" * 8, seckey=b"Bb" * 16)
    values.update(changes)
    return PC_HEADER + b"\\".join(item for k, v in values.items() for item in (k.encode(), v))


def connected_fixture(**changes):
    profile = dict(game=b"", clients=b"2", hostname=b"PERSONAL", hostaddr=base64.b64encode(CONNECTED))
    profile.update(changes)
    return fixture(**profile)


class PartyCodecTests(unittest.TestCase):
    def test_discovery_demo_is_public_and_offline(self):
        with patch("socket.socket", side_effect=AssertionError("unexpected network use")):
            trial = party_codec.demo()
        self.assertEqual(trial["ps5_search"],
                         {"kind": "search", "wire": "ps5", "command": "2getinfo xxx", "bytes": 20})
        self.assertEqual(trial["pc_search"],
                         {"kind": "search", "wire": "pc", "command": "2getinfo xxx", "bytes": 16})
        self.assertEqual(party_codec.describe_public(discovery.T5_QUERY),
                         {"kind": "search", "wire": "pc", "command": "getinfo xxx", "bytes": 15})
        for key in ("network_used", "session_translated", "compatibility_established"):
            self.assertIs(trial[key], False)
        for private in ("hostname", "secid", "seckey", "hostaddr"):
            self.assertNotIn(private, json.dumps(trial))
        for key, wire, version in (("synthetic_pc_listing", "pc", 3141), ("ps5_preview", "ps5", 3145)):
            self.assertEqual(trial[key], {"kind": "listing", "wire": wire, "protocol": version,
                                          "mapname": "zombie_theater", "gametype": "zom",
                                          "clients": 2, "capacity": 4})

    def test_projection_matches_public_preview_even_for_private_or_normalized_listings(self):
        demo = party_codec.demo()
        packet = connected_fixture(hostname=b"ANOTHER PRIVATE NAME", extra=b"DO NOT SHOW")
        for pc in (packet, PC_HEADER + b"\\" + packet[len(PC_HEADER):] + b"\n\x00"):
            self.assertEqual(party_codec.describe_public(pc), demo["synthetic_pc_listing"])
            for preview in (False, True):
                reply = party_codec.to_console_listing(pc, HOST, 53001, connected=True, public_only=preview)
                self.assertEqual(party_codec.describe_public(reply), demo["ps5_preview"])

    def test_unknown_or_malformed_messages_remain_opaque(self):
        wrong_version = FRIENDS.replace(b"3145", b"3141")
        malformed = [None, b"", b"\x01\x02" + b"PRIVATE", QUERY[:-1], QUERY + b"x",
                     discovery.PARTY_QUERY + b"EXTRA", FRIENDS, FRIENDS + b"\x00\x00",
                     wrong_version + discovery.lan_checksum(wrong_version[2:]),
                     fixture() + rb"\SEcId\PRIVATE", fixture() + b"x" * 1024]
        malformed.extend(fixture(**{key: value}) for key, value in (
            ("protocol", b"3145"), ("clients", b"5"), ("com_maxclients", b"3"),
            ("challenge", b"wrong"), ("mapname", b"other"), ("gametype", b"other"),
            ("hostname", b""), ("hw", b"a")))
        for packet in malformed:
            self.assertEqual(party_codec.describe_public(packet), {"kind": "opaque"})

    def test_connected_listing_keeps_only_the_selected_endpoint_and_opaque_invitation(self):
        self.assertEqual(len(CONNECTED), 25)
        endpoint = IP + (53001).to_bytes(2, "little")
        expected_route = endpoint + UNUSED * 4 + endpoint + b"\x01"
        # Both vacant slot encodings are supported. Neither the host name nor
        # the fourth endpoint may survive even in a full invite.
        for raw in (CONNECTED, CONNECTED[:6] + bytes(12) + CONNECTED[18:]):
            packet = connected_fixture(hostaddr=base64.b64encode(raw))
            result = party_codec.to_console_listing(packet, HOST, 53001, connected=True)
            self.assertTrue(discovery.valid_lan_checksum(result))
            self.assertEqual(result[:-2], FRIENDS + INVITE + base64.b64encode(expected_route))
            decoded = base64.b64decode(result[:-2].split(b"\\hostaddr\\")[1], validate=True)
            self.assertNotIn(EXTERNAL[:4], decoded)
            self.assertNotIn(b"PERSONAL", result)
            self.assertNotIn(b"PRIVATE", result)
            preview = party_codec.to_console_listing(packet, HOST, 53001, connected=True, public_only=True)
            self.assertEqual(preview[:-2], FRIENDS)
            self.assertTrue(discovery.valid_lan_checksum(preview))
            self.assertEqual(discovery.describe(preview[:-2], framed=True)["session"]["state"], "absent")

    def test_connected_profile_is_explicit_and_strictly_unmodded_two_of_four(self):
        with self.assertRaises(ValueError):
            party_codec.to_console_listing(connected_fixture(), HOST, 3074)
        for value in (None, 1, "true"):
            with self.assertRaises(ValueError):
                party_codec.to_console_listing(connected_fixture(), HOST, 3074, connected=value)
        invalid = [fixture(), connected_fixture() + rb"\game\other"]
        invalid.extend(connected_fixture(**{key: value}) for key, value in (
            ("game", b"mods/t5zr_party"), ("game", b"other"), ("hostname", b""),
            ("clients", b"1"), ("clients", b"3"), ("clients", b"02"), ("com_maxclients", b"3"),
            ("mapname", b"other"), ("gametype", b"other"), ("protocol", b"3145"),
            ("challenge", b"xyz"), ("hw", b"none"), ("secid", b""), ("seckey", b"short"),
        ))
        for packet in invalid:
            for preview in (False, True):
                with self.assertRaises(ValueError) as err:
                    party_codec.to_console_listing(packet, HOST, 3074, connected=True, public_only=preview)
                self.assertNotIn("PERSONAL", str(err.exception))

    def test_connected_route_rejects_mismatches_before_exposing_any_fields(self):
        for raw in (CONNECTED[:-1], CONNECTED + bytes(12), NATIVE,
                    bytes((192, 168, 22, 24)) + CONNECTED[4:],
                    IP + (3075).to_bytes(2, "little") + CONNECTED[6:],
                    CONNECTED[:6] + EXTERNAL + CONNECTED[12:],
                    CONNECTED[:12] + EXTERNAL + CONNECTED[18:],
                    CONNECTED[:22] + bytes(2) + CONNECTED[-1:]):
            for preview in (False, True):
                with self.assertRaises(ValueError):
                    party_codec.to_console_listing(connected_fixture(hostaddr=base64.b64encode(raw)),
                                                   HOST, 3074, connected=True, public_only=preview)

    def test_exact_console_query_selects_the_party_handler(self):
        self.assertEqual(party_codec.to_pc_query(QUERY), b"\xff\xff\xff\xff2getinfo xxx")
        for i in range(len(QUERY)):
            changed = bytearray(QUERY)
            changed[i] ^= 1
            self.assertIsNone(party_codec.to_pc_query(bytes(changed)))
        for invalid in (QUERY[:-1], QUERY + b"\x00", discovery.PARTY_QUERY, discovery.T5_QUERY):
            self.assertIsNone(party_codec.to_pc_query(invalid))
        other = QUERY[2:-2].replace(b"xxx", b"xyz")
        self.assertIsNone(party_codec.to_pc_query(QUERY[:2] + other + discovery.lan_checksum(other)))

    def test_known_answers_for_direct_and_bound_relay(self):
        endpoints = {
            3074: b"wKgWFwIMAP8A/wAAAP8A/wAAAP8A/wAAAP8A/wAAwKgWFwIMAQ==\x33\x50",
            28965: b"wKgWFyVxAP8A/wAAAP8A/wAAAP8A/wAAAP8A/wAAwKgWFyVxAQ==\x18\xf6",
        }
        for port, expected in endpoints.items():
            native = fixture()
            normalized = PC_HEADER + b"\\" + native[len(PC_HEADER):] + b"\n\x00"
            for listing in (native, normalized):
                result = party_codec.to_console_listing(listing, HOST, port)
                self.assertEqual(result, PUBLIC + INVITE + expected)
                self.assertEqual(len(result), 260)
                self.assertTrue(discovery.valid_lan_checksum(result))

    def test_preview_omits_all_invitation_fields_and_uses_odd_length_checksum(self):
        output = party_codec.to_console_listing(fixture(), HOST, 3074, public_only=True)
        self.assertEqual(output, PUBLIC + b"\x83\x00")
        self.assertEqual(len(output), 135)
        self.assertEqual(discovery.describe(output[:-2], framed=True)["session"]["state"], "absent")
        for invalid in (None, 0, "false"):
            with self.assertRaises(ValueError):
                party_codec.to_console_listing(fixture(), HOST, 3074, public_only=invalid)

    def test_route_uses_only_the_chosen_private_endpoint(self):
        for port in (1024, 49152, 65535):
            result = party_codec.to_console_listing(fixture(), HOST, port)
            route = base64.b64decode(result[:-2].split(b"\\hostaddr\\")[1], validate=True)
            self.assertEqual(route[:6], IP + port.to_bytes(2, "little"))
            self.assertEqual(route[30:36], route[:6])
        for invalid in (0, 1023, 65536, "3074", 3074.0, None):
            with self.assertRaises(ValueError):
                party_codec.to_console_listing(fixture(), HOST, invalid)
        for host in ("127.0.0.1", "0.0.0.0", "224.1.1.1", "example.org", "192.168.22.24", "::1"):
            with self.assertRaises(ValueError):
                party_codec.to_console_listing(fixture(), host, 3074)

    def test_rejects_malformed_or_wrong_profile_even_in_preview(self):
        invalid = [fixture(**{name: value}) for name, value in (
            ("game", b"wrong"), ("challenge", b"xyz"), ("protocol", b"3145"),
            ("hostname", b"other"), ("gametype", b"other"), ("mapname", b"other"),
            ("clients", b"2"), ("com_maxclients", b"5"), ("hw", b"1234"),
            ("secid", b""), ("seckey", b"z" * 32), ("hostaddr", b"x"),
        )]
        invalid.extend((fixture() + rb"\SeCiD\duplicate", fixture() + b"\x00junk",
                        fixture() + b"x" * 1024, fixture().split(b"\\secid")[0]))
        for packet in invalid:
            for public in (False, True):
                with self.assertRaises(ValueError) as err:
                    party_codec.to_console_listing(packet, HOST, 3074, public_only=public)
                self.assertNotIn("PRIVATE", str(err.exception))
