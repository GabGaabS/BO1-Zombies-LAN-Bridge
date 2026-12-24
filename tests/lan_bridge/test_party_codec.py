"""Synthetic, byte-for-byte contract for the two directions of LAN discovery."""

import base64
import unittest

from tools.lan_bridge import discovery, party_codec


HOST = "192.168.22.23"
QUERY = bytes.fromhex("0004 ffffffff 32676574696e666f 20 787878 ff55")
PC_HEADER = b"\xff\xff\xff\xffinfoResponse\n"
IP = bytes((192, 168, 22, 23))
NATIVE = IP + b"\x02\x0c" + bytes(12) + b"\x7f\x00\x00\x01\x02\x0c\x01"
PUBLIC = (b"\x04\x00" + PC_HEADER + rb"\challenge\xxx\protocol\3145\hostname\T5ZR-LAN"
          rb"\mapname\zombie_theater\clients\1\com_maxclients\4\gametype\zom\hw\1")
INVITE = b"\\seckey\\" + b"Bb" * 16 + b"\\secid\\" + b"Aa" * 8 + b"\\hostaddr\\"


def fixture(**changes):
    # Deliberately different order and an extra field that must stay on the PC.
    values = dict(game=b"mods/t5zr_party", protocol=b"3141", clients=b"1",
                  hostname=b"T5ZR-LAN", mapname=b"zombie_theater", challenge=b"xxx",
                  com_maxclients=b"4", gametype=b"zom", hw=b"1", extra=b"PRIVATE",
                  hostaddr=base64.b64encode(NATIVE), secid=b"Aa" * 8, seckey=b"Bb" * 16)
    values.update(changes)
    return PC_HEADER + b"\\".join(item for k, v in values.items() for item in (k.encode(), v))


class PartyCodecTests(unittest.TestCase):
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
