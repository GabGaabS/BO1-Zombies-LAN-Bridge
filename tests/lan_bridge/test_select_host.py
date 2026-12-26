import base64
import socket
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.lan_bridge.lan_menu import host_transport, select_host as pick


HOST = "192.168.22.23"
GUEST = "192.168.22.99"
LABEL = "Kino-001122aa"
PROFILE = "kino_lan_party_a1234567"
OPEN = f"Binding to {HOST}:3074\r\nBound DW port to 3074\r\n".encode()
LAN_ENDPOINT = bytes((192, 168, 22, 23, 2, 12))
LOOPBACK = bytes((127, 0, 0, 7, 2, 12))
VACANT = bytes((0, 255, 0, 255, 0, 0))


def native_listing(route):
    prefix, _ = pick.public_listing(LABEL, HOST).rsplit(b"\\", 1)
    return prefix + b"\\" + base64.b64encode(route) + rb"\secid\PRIVATE_ID\seckey\PRIVATE_KEY" + b"\n\x00"


def sample(**changes):
    settings = dict(systemlink=1, onlinegame=0, shortversion="r5369", zombiemode=1,
                    party_host=1, systemlinkparty=1, systemlinkpartyandhost=1,
                    xblive_privatematch=0, ui_mapname="zombie_theater", ui_gametype="zom",
                    party_maxplayers=4, ui_netSource=0, fs_game="mods/t5zr_party",
                    mapname="frontend", sv_hostname=LABEL)
    settings.update(changes)
    return OPEN * 3 + pick.status.HEADER + b"\r\n" + b"".join(
        f'"{k}" is: "{v}^7" default: "PRIVATE"\r\n'.encode() for k, v in settings.items())


class SelectorTests(unittest.TestCase):
    def test_transport_requires_the_same_unambiguous_game_owner(self):
        def table(*rows):
            return struct.pack("<I", len(rows)) + b"".join(
                struct.pack("<III", address, socket.htons(port), pid) for address, port, pid in rows)

        a = (0, 3074, 101)
        b = (0, 28964, 101)
        self.assertEqual(host_transport.owner_from_table(table(a, b, (0, 50001, 102))), 101)
        for data in (b"", table(a), table(a, b)[:-1], table(a, b, a),
                     table((1, 3074, 101), b), table(a, (0, 28964, 102))):
            with self.assertRaises(ValueError):
                host_transport.owner_from_table(data)

    def test_switch_needs_fresh_readback_and_rechecks_process_and_lobby(self):
        def snapshot(mode, **changes):
            return sample(party_playerCount=1, com_useRawUDP=mode, net_noudp=0,
                          net_port=28964, showpackets=0, **changes)[len(OPEN) * 3:]

        with tempfile.TemporaryDirectory() as root, \
                patch.object(host_transport, "local_owner", return_value=101) as owner, \
                patch.object(host_transport.select, "select", return_value=([], [], [])), \
                patch.object(host_transport.time, "monotonic", return_value=0), patch("builtins.print"):
            path = Path(root) / "console.log"
            path.write_bytes(snapshot(1))
            guard = host_transport.TransportCheck(path, LABEL)

            def change(_):
                with path.open("ab") as log:
                    log.write(snapshot(0))

            with patch.object(host_transport.time, "sleep", side_effect=change) as sleep:
                guard.wait(object(), 95)
            sleep.assert_called_once()
            guard.check()
            owner.return_value = 102
            with self.assertRaises(ValueError):
                guard.check()
            owner.return_value = 101
            for extra in (b"Calling Party_StopParty\n", b"Calling dwCreateSession\n", snapshot(0)):
                path.write_bytes(snapshot(1) + snapshot(0) + extra)
                with self.assertRaises(ValueError):
                    guard.check()
            for bad in (snapshot(1), snapshot(0, party_host=0), snapshot(0, sv_hostname="Kino-001122bb")):
                path.write_bytes(snapshot(1) + bad)
                with self.assertRaises(ValueError):
                    guard.check()

    def test_switch_stops_on_early_packet_or_timeout(self):
        with tempfile.TemporaryDirectory() as root, \
                patch.object(host_transport, "local_owner", return_value=101), patch("builtins.print"):
            path = Path(root) / "console.log"
            path.write_bytes(sample(party_playerCount=1, com_useRawUDP=1, net_noudp=0, net_port=28964, showpackets=0))
            guard = host_transport.TransportCheck(path, LABEL)
            with patch.object(host_transport.select, "select", return_value=([1], [], [])):
                with self.assertRaisesRegex(ValueError, "Datagramme"):
                    guard.wait(object(), float("inf"))
            with self.assertRaisesRegex(ValueError, "temps"):
                guard.wait(object(), 0)

    def test_native_occupancy_does_not_authorize_forwarding_a_joined_lobby(self):
        packet = native_listing(LAN_ENDPOINT + VACANT * 2 + LOOPBACK + b"\x01")
        for n in range(1, 5):
            listing = packet.replace(rb"\clients\1", rb"\clients" + b"\\" + str(n).encode())
            self.assertEqual(pick.native_count(listing), n)
            if n > 1:
                with self.assertRaises(ValueError):
                    pick.check_native(listing)
        for bad in (b"0", b"5", b"", b"01", rb"1\Clients\2"):
            with self.assertRaises(ValueError):
                pick.native_count(packet.replace(rb"\clients\1", rb"\clients" + b"\\" + bad))
        for bad in (packet.replace(b"zombie_theater", b"frontend"), packet.replace(b"PRIVATE_KEY", b""),
                    packet.replace(rb"\com_maxclients\4", rb"\com_maxclients\3")):
            with self.assertRaises(ValueError):
                pick.native_count(bad)

    @patch.object(pick, "fresh_listing")
    @patch.object(pick.socket, "socket")
    def test_native_count_prints_only_fresh_count_and_opens_no_relay(self, sock, fresh):
        packet = native_listing(LAN_ENDPOINT + VACANT * 2 + LOOPBACK + b"\x01")
        fresh.return_value = packet.replace(rb"\clients\1", rb"\clients\2")
        with patch("builtins.print") as printed:
            pick.main([PROFILE, HOST, GUEST, "--native-count", LABEL])
            printed.assert_called_once_with("Fiche LAN du fixe · 2/4")
        fresh.assert_called_once_with(PROFILE, HOST, GUEST, LABEL)
        sock.assert_not_called()

    def test_local_slots_change_only_the_two_vacant_endpoints(self):
        for flag in (b"\x00", b"\x01"):
            route = LAN_ENDPOINT + VACANT + bytes(6) + LOOPBACK + flag
            packet = native_listing(route)
            self.assertEqual(pick.lan_destination(packet, HOST, local_slots_only=True),
                             native_listing(LAN_ENDPOINT * 3 + LOOPBACK + flag))
            self.assertEqual(pick.lan_destination(packet, HOST, fill_unused=True),
                             native_listing(LAN_ENDPOINT * 4 + flag))

    def test_local_slots_reject_unexpected_addresses_and_conflicting_modes(self):
        route = LAN_ENDPOINT + VACANT * 2 + LOOPBACK + b"\x01"
        occupied = LAN_ENDPOINT[:4] + bytes(2)
        for offset, replacement in ((0, LOOPBACK), (6, occupied), (12, occupied), (18, LAN_ENDPOINT)):
            invalid = native_listing(route[:offset] + replacement + route[offset+6:])
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                pick.lan_destination(invalid, HOST, local_slots_only=True)
        for conflict in ({"relay": True}, {"fill_unused": True}):
            with self.assertRaises(ValueError):
                pick.lan_destination(native_listing(route), HOST, local_slots_only=True, **conflict)
        with patch.object(pick.socket, "socket") as socket:
            with self.assertRaises(ValueError):
                pick.publish_native(PROFILE, HOST, GUEST, LABEL, local_slots_only=True)
            socket.assert_not_called()

    @patch.object(pick, "fresh_listing")
    @patch.object(pick.socket, "socket")
    def test_local_slots_cli_waits_for_one_request_and_never_relays(self, socket, fresh):
        args = [PROFILE, HOST, GUEST, "--native-local-slots-reply", LABEL]
        udp = socket.return_value.__enter__.return_value
        fresh.return_value = native_listing(LAN_ENDPOINT + VACANT * 2 + LOOPBACK + b"\x01")
        udp.send.side_effect = len
        with patch("builtins.print") as printed:
            udp.recv.side_effect = pick.socket.timeout()
            pick.main(args)
            fresh.assert_not_called()
            udp.send.assert_not_called()
            udp.reset_mock()
            udp.recv.side_effect = [b"other", pick.discovery.T5_QUERY, pick.discovery.T5_QUERY]
            pick.main(args)
            self.assertNotIn("PRIVATE", str(printed.call_args_list))
        udp.bind.assert_called_once_with((HOST, 28965))
        udp.connect.assert_called_once_with((GUEST, 28964))
        self.assertEqual(udp.recv.call_count, 2)
        fresh.assert_called_once_with(PROFILE, HOST, GUEST, LABEL)
        udp.send.assert_called_once_with(native_listing(LAN_ENDPOINT * 3 + LOOPBACK + b"\x01"))
        udp.sendto.assert_not_called()
        with patch("sys.stderr"), self.assertRaises(SystemExit) as exc:
            pick.main(args + ["--native-join", LABEL])
        self.assertEqual(exc.exception.code, 2)

    def test_completed_host_readback_never_uses_an_old_count_or_the_browser(self):
        complete = sample(party_playerCount=2, showpackets=0)
        report = pick.status.host_report
        self.assertIn("2/4", report(complete))
        self.assertNotIn("PRIVATE", report(complete))
        self.assertIn("1/4", report(complete + sample(party_playerCount=1, showpackets=0)))
        for data in (complete[:-1], complete + sample(), complete + b"Calling Party_StopParty\n",
                     sample(party_playerCount=5, showpackets=0),
                     sample(mapname="zombie_theater", party_playerCount=2, showpackets=0),
                     sample(party_playerCount=2, party_host=0, showpackets=0),
                     sample() + b"1 servers listed in browser with 2 players.\n"):
            self.assertNotIn("/4", report(data))

    @patch.object(pick, "checked_host", return_value=LABEL)
    @patch.object(pick.socket, "socket")
    def test_native_probe_does_not_log_or_forward_the_reply(self, sock, check):
        from unittest.mock import MagicMock
        local, route, listener = [MagicMock() for _ in range(3)]
        for item in (local, route, listener):
            item.__enter__.return_value = item
        sock.side_effect = [local, route, listener]
        virtual = "172.20.16.1"
        route.getsockname.return_value = (virtual, 50100)
        packet = pick.discovery.INFO_RESPONSE + b"PRIVATE"
        listener.recvfrom.side_effect = [(packet, (GUEST, pick.PORT)), (packet, (HOST, 3074)),
                                         (b"other", (HOST, pick.PORT)), (packet, (virtual, pick.PORT)),
                                         pick.socket.timeout()]
        with patch("builtins.print") as printed:
            answer = pick.local_probe(PROFILE, HOST, GUEST)
        self.assertIn("autre interface", answer)
        self.assertNotIn("PRIVATE", answer + str(printed.call_args_list))
        local.bind.assert_called_once_with((HOST, 0))
        route.connect.assert_called_once_with(("255.255.255.255", pick.PORT))
        route.sendto.assert_not_called()
        check.assert_called_once_with(PROFILE, HOST, GUEST)
        listener.bind.assert_called_once_with(("0.0.0.0", 0))
        listener.connect.assert_not_called()
        listener.sendto.assert_called_once_with(b"\xff" * 4 + b"2getinfo xxx", (HOST, 28964))

    @patch.object(pick, "checked_host", return_value=LABEL)
    @patch.object(pick.socket, "socket")
    def test_watch_uses_a_stable_discovery_port_and_guest_only(self, socket, check):
        udp = socket.return_value.__enter__.return_value
        expected = pick.public_listing(LABEL, HOST) + b"\n" + LABEL.encode() + b"\n"
        udp.send.return_value = len(expected)
        with patch.object(pick, "watch_info", side_effect=lambda sock, send, **kw: send(0)), patch("builtins.print"):
            pick.publish(PROFILE, HOST, GUEST, LABEL, solo_host=True, watch=True)
        udp.connect.assert_called_once_with((GUEST, pick.PORT))
        udp.bind.assert_called_once_with((HOST, 28965))
        udp.send.assert_called_once_with(expected)
        check.assert_called_once_with(PROFILE, HOST, GUEST)

    def test_only_exact_guest_requests_and_one_initial_announcement_share_three_sends(self):
        from unittest.mock import Mock
        info = pick.discovery.T5_QUERY
        for replies, only, expected, times in [
                ([], False, 0, [0]), ([], True, 0, []),
                ([(1, b"other"), (54, info), (59, info+b"x")], False, 1, [0, 54]),
                ([(1, info), (2, info), (3, info)], False, 2, [0, 1, 2]),
                ([(5, b"other"), (119, info), (119, info)], True, 1, [119]),
                ([(120, info)], True, 0, [])]:
            now = 0
            udp = Mock()
            sent = []

            def receive(limit):
                nonlocal now
                if replies:
                    now, data = replies.pop(0)
                    return data
                now += udp.settimeout.call_args.args[0]
                raise pick.socket.timeout()

            udp.recv.side_effect = receive
            with patch.object(pick.time, "monotonic", side_effect=lambda: now), patch("builtins.print"):
                self.assertEqual(pick.watch_info(udp, lambda i: sent.append(now), reply_only=only), expected)
            self.assertEqual(sent, times)
            self.assertLessEqual(now, 120 if only else 60)

    def test_solo_host_listing_carries_only_the_pc_lan_endpoint(self):
        packet = pick.public_listing(LABEL, HOST)
        header = pick.discovery.INFO_RESPONSE
        self.assertTrue(packet.startswith(header + b"\\"))
        raw = packet[len(header)+1:].split(b"\\")
        record = dict(zip(raw[::2], raw[1::2]))
        self.assertEqual(pick.discovery.seats(record), (1, 4))
        self.assertFalse({b"secid", b"seckey"} & record.keys())
        endpoint = bytes((192, 168, 22, 23, 2, 12))
        empty = bytes((0, 255, 0, 255, 0, 0))
        self.assertEqual(base64.b64decode(record[b"hostaddr"], validate=True),
                         endpoint + empty + empty + endpoint + b"\x01")
        repeated = pick.public_listing(LABEL, HOST, repeat_lan=True)
        self.assertEqual(repeated, packet.replace(record[b"hostaddr"], base64.b64encode(endpoint * 4 + b"\x01")))
        with self.assertRaises(ValueError):
            pick.public_listing(LABEL, repeat_lan=True)

    @patch.object(pick.time, "sleep")
    @patch.object(pick, "checked_host")
    @patch.object(pick.socket, "socket")
    def test_public_preview_is_scoped_bounded_and_stops_on_host_change(self, socket, check, sleep):
        packet = pick.public_listing(LABEL)
        head = pick.discovery.INFO_RESPONSE + b"\\"
        self.assertTrue(packet.startswith(head))
        parts = packet[len(head):].split(b"\\")
        self.assertEqual(parts[::2], [b"challenge", b"protocol", b"hostname", b"mapname",
                                       b"gametype", b"com_maxclients", b"game"])
        self.assertEqual(parts[1::2], [b"xxx", b"3141", LABEL.encode(), b"zombie_theater",
                                       b"zom", b"4", b"mods/t5zr_party"])
        udp = socket.return_value.__enter__.return_value
        udp.send.return_value = len(packet)
        check.return_value = LABEL
        with patch("builtins.print"):
            pick.publish(PROFILE, HOST, GUEST, LABEL)
            udp.bind.assert_called_once_with((HOST, 0))
            udp.connect.assert_called_once_with((GUEST, 28964))
            self.assertEqual(udp.send.call_count, 3)
            self.assertEqual(sleep.call_count, 2)
            udp.send.reset_mock()
            check.side_effect = [LABEL, "Kino-001122bb"]
            with self.assertRaises(ValueError):
                pick.publish(PROFILE, HOST, GUEST, LABEL)
            udp.send.assert_called_once_with(packet)
            with self.assertRaises(ValueError):
                pick.publish(PROFILE, HOST, HOST, LABEL)
            udp.send.assert_called_once_with(packet)

    def test_only_two_different_peers_on_the_same_private_network(self):
        self.assertEqual(pick.lan_pair(HOST, GUEST), (HOST, GUEST))
        for bad in (HOST, "192.168.22.255", "192.168.22.0", "192.168.23.3", "x&echo", "127.0.0.1"):
            with self.assertRaises(ValueError):
                pick.lan_pair(HOST, bad)
        with self.assertRaises(ValueError):
            pick.lan_pair("203.0.113.1", "203.0.113.3")

    def test_only_supported_lan_builds_accepted(self):
        for build in ("r5369", "r5417"):
            self.assertEqual(pick.read_host(sample(shortversion=build), HOST), LABEL)
            for change in (dict(onlinegame=1), dict(systemlink=0), dict(fs_game="mods/t5zr_link")):
                with self.subTest(build=build, change=change), self.assertRaises(ValueError):
                    pick.read_host(sample(shortversion=build, **change), HOST)
        for build in ("", "5417", "R5417", "r54170", "r5417-dev", "r5418", "r5369 "):
            with self.subTest(build=build), self.assertRaises(ValueError):
                pick.read_host(sample(shortversion=build), HOST)

    def test_wrong_interface_stale_or_changed_host_rejected(self):
        for bad in (sample()[len(OPEN):], sample()+b"Binding to 172.16.0.1:3074\n",
                    sample()+b"Party_StopParty\n", sample(mapname="zombie_theater"),
                    sample(onlinegame=1), sample(sv_hostname="Kino-&echo"), sample(party_host=0),
                    sample()+b"Loading fastfile 'zombie_theater'\n"):
            with self.assertRaises(ValueError):
                pick.read_host(bad, HOST)

    @patch.object(pick.socket, "socket")
    def test_public_settings_must_match_exactly(self, socket):
        udp = socket.return_value.__enter__.return_value
        prefix = pick.settings_prefix(LABEL)
        udp.recv.return_value = prefix + b" PRIVATE"
        pick.verify(HOST, LABEL)
        udp.connect.assert_called_once_with((HOST, 28964))
        udp.send.assert_called_once_with(pick.lobby.REQUEST)
        for bad in (prefix+b"wrong", prefix.replace(b"frontend", b"zombie_theater"),
                    prefix.replace(b"001122aa", b"001122ab"), prefix + b" " * 1025):
            udp.recv.return_value = bad
            with self.assertRaises(ValueError):
                pick.verify(HOST, LABEL)

    @patch.object(pick, "verify")
    def test_selector_omits_raw_log_and_never_joins_an_example(self, verify):
        with tempfile.TemporaryDirectory() as parent, patch.object(pick.run, "PROFILES", Path(parent)):
            log = Path(parent) / PROFILE / pick.run.PARTY / "console.log"
            log.parent.mkdir(parents=True)
            log.write_bytes(sample())
            output = pick.build(PROFILE, HOST, GUEST)
            verify.assert_called_once_with(HOST, LABEL)
            data = output.read_text("ascii")
            self.assertIn("$titles=@('Plutonium T5 Co-Op (r5369) (LAN)','Plutonium T5 Co-Op (r5417) (LAN)')", data)
            self.assertIn("$_.Path -eq $exe -and $_.MainWindowTitle -cin $titles", data)
            for name in (HOST, GUEST, LABEL, "connectReq", "getinfo xxx", "Profil du fixe confirme",
                         "Ce controle ne dit pas quel salon", "annule avec Echap"):
                self.assertIn(name, data)
            for token in ("PRIVATE", "JoinServer", "CL_ConnectParty", "connect ", "__UNTIL__", "cmd /c"):
                self.assertNotIn(token, data)
            with self.assertRaises(FileExistsError):
                pick.build(PROFILE, HOST, GUEST)
