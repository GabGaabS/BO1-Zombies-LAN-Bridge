"""Offline tests only. No Windows host, network socket or real session needed."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import socket
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tools.lan_bridge import connected_listing as listing


HOST, ALT = "192.168.22.23", "172.20.2.3"
STATE = HOST, 24, 2, 98, 1024
LAN_READBACK = (b'"onlinegame" is: "0" default: "0"\n'
                b'"systemlink" is: "1" default: "0"\n'
                b'"com_useRawUDP" is: "1" default: "0"\n')
REPLY = listing.discovery.INFO_RESPONSE + (
    b"\\challenge\\xxx\\protocol\\3141\\hostname\\PRIVATE\\mapname\\zombie_theater"
    b"\\clients\\2\\com_maxclients\\4\\gametype\\zom\\secid\\SECRET1"
    b"\\seckey\\SECRET2\\hostaddr\\SECRET3\n\0"
)


class ConnectedListingTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.out = stack.enter_context(redirect_stdout(StringIO()))
        self.errors = stack.enter_context(redirect_stderr(StringIO()))
        self.snap = stack.enter_context(patch.object(listing, "snapshot", return_value=STATE))
        stack.enter_context(patch.object(socket, "SO_EXCLUSIVEADDRUSE", 4, create=True))
        self.sockets = stack.enter_context(patch.object(socket, "socket"))
        guard, listener, route = MagicMock(), MagicMock(), MagicMock()
        self.sockets.side_effect = [guard, listener, route]
        self.guard, self.listener, self.route = [s.__enter__.return_value for s in (guard, listener, route)]
        self.listener.sendto.return_value = len(listing.discovery.PARTY_QUERY)
        self.route.getsockname.return_value = ALT, 55001

    def tearDown(self):
        for value in (HOST, ALT, "SECRET", "PRIVATE"):
            self.assertNotIn(value, self.out.getvalue() + self.errors.getvalue())

    def test_explicit_opt_in_before_host_check(self):
        with self.assertRaises(SystemExit):
            listing.main([])
        self.snap.assert_not_called()
        self.sockets.assert_not_called()

    def test_one_local_query_can_receive_on_second_interface(self):
        self.listener.recvfrom.side_effect = [
            (REPLY, ("192.168.22.24", 28960)), (REPLY, (HOST, 28964)), (REPLY, (ALT, 28960))]
        listing.main(["--confirm-connected-kino"])
        self.guard.bind.assert_called_once_with((HOST, 0))
        self.listener.bind.assert_called_once_with(("0.0.0.0", 0))
        self.listener.sendto.assert_called_once_with(listing.discovery.PARTY_QUERY, (HOST, 28960))
        self.guard.sendto.assert_not_called()
        self.route.sendto.assert_not_called()
        self.assertEqual(self.snap.call_count, 2)
        result = json.loads(self.out.getvalue())
        self.assertEqual(result["source"], "other_local_interface")
        self.assertEqual(result["players"], 2)
        self.assertTrue(result["kino_zombies"] and result["t5_protocol"])
        self.assertEqual(result["session_fields"]["state"], "present_unverified")

    def test_invalid_or_changed_host_never_returns_a_listing(self):
        self.snap.side_effect = ValueError("PRIVATE")
        with self.assertRaises(SystemExit):
            listing.main(["--confirm-connected-kino"])
        self.sockets.assert_not_called()
        self.snap.side_effect = [STATE, (*STATE[:-1], 1025)]
        self.listener.recvfrom.return_value = REPLY, (HOST, 28960)
        with self.assertRaisesRegex(ValueError, "changed"):
            listing.probe()
        self.assertFalse(self.out.getvalue())

    def test_route_and_bind_must_be_local_before_sending(self):
        self.route.getsockname.return_value = "192.0.2.1", 55001
        with self.assertRaises(ValueError):
            listing.probe()
        self.listener.sendto.assert_not_called()

    def test_nonlocal_address_cannot_be_bound(self):
        self.guard.bind.side_effect = OSError("PRIVATE")
        with self.assertRaises(SystemExit):
            listing.main(["--confirm-connected-kino"])
        self.listener.sendto.assert_not_called()

    def test_timeout_does_not_retry(self):
        self.listener.recvfrom.side_effect = socket.timeout
        self.assertEqual(listing.probe(), {"result": "timeout"})
        self.listener.sendto.assert_called_once()

    def test_window_counts_only_local_dispatch_before_restore(self):
        on = b'"com_useRawUDP" is: "1^7" default: "0^7"\n'
        off = b'"com_useRawUDP" is: "0^7" default: "0^7"\n'
        dispatch = b"oob: 2getinfo from " + HOST.encode() + b"\n"
        def append(data):
            with path.open("ab") as stream:
                stream.write(data)

        def send(*args):
            append(dispatch + b"oob: 2getinfo from 192.168.22.50\n" +
                   b"Ignoring getInfo message because we are not the party host\n" +
                   off + dispatch)
            return len(listing.discovery.PARTY_QUERY)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "console.log")
            path.write_bytes(dispatch + on + off)
            self.listener.sendto.side_effect = send
            self.listener.recvfrom.side_effect = socket.timeout
            with (patch.object(listing, "log_path", return_value=path),
                  patch.object(listing.time, "sleep", side_effect=lambda _: append(on)),
                  patch.object(listing.host_transport, "local_owner", return_value=STATE[3]) as owner):
                result = listing.probe(on_raw_window=True)
            owner.assert_called_once_with(game_port=28960)
            self.listener.sendto.assert_called_once()
            self.assertEqual(result, {"result": "timeout", "local_dispatch": 1,
                                      "not_host_markers": 1, "raw_restored": True})

    def test_discard_if_group_changes_or_transport_closes_before_send(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "console.log")
            for early in (True, False):
                path.write_bytes(b"")
                start = listing.party_events.begin(path)
                path.write_bytes(b'"com_useRawUDP" is: "1" default: "0"\n' +
                                 (b'"com_useRawUDP" is: "0" default: "0"\n' if early else b""))
                sent = listing.party_events.begin(path)
                if not early:
                    with path.open("ab") as stream:
                        stream.write(b"Calling Party_StopParty\n")
                with self.assertRaises(ValueError):
                    listing.dispatch_report(path, start, sent, HOST)

    def test_only_a_complete_current_readback_opens_the_window(self):
        on = b'"com_useRawUDP" is: "1^7" default: "0^7"\n'
        self.assertFalse(listing.raw_window(b"]com_useRawUDP 1\n" + on[:-1]))
        self.assertTrue(listing.raw_window(on))
        for reset in (b"Calling Party_StopParty", b"]com_useRawUDP 0", b"]systemlink 1",
                      b'"com_useRawUDP" is: "0" default: "0"'):
            with self.assertRaises(ValueError):
                listing.raw_window(on + reset + b"\n")

    def test_no_query_if_window_expires_or_owner_changes(self):
        with patch.object(listing, "await_raw", side_effect=ValueError) as wait:
            with self.assertRaises(ValueError):
                listing.probe(on_raw_window=True)
            wait.assert_called_once_with(STATE[3], lan=False)
        self.listener.sendto.assert_not_called()

    def test_require_both_menu_flags_before_raw_trigger(self):
        offline = b'"onlinegame" is: "0^7" default: "0^7"\n'
        local = b'"systemlink" is: "1^7" default: "0^7"\n'
        raw = b'"com_useRawUDP" is: "1^7" default: "0^7"\n'
        self.assertTrue(listing.raw_window(offline + local + raw, lan=True))
        self.assertFalse(listing.raw_window(offline + local + raw[:-1], lan=True))
        self.assertFalse(listing.raw_window(offline + local + raw + b"Calling Party_Stop", lan=True))
        for data in (raw, offline + raw, local + raw, local + offline + raw,
                     offline + local + raw + raw, offline + local + raw + offline,
                     offline.replace(b"0^7", b"1^7") + local + raw, offline + local + local + raw):
            with self.assertRaises(ValueError):
                listing.raw_window(data, lan=True)
        with self.assertRaises(SystemExit):
            listing.main(["--confirm-connected-kino", "--on-raw-window", "--on-lan-window"])
        self.listener.sendto.assert_not_called()

    def test_group_change_during_bind_blocks_even_the_local_query(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "console.log")
            path.write_bytes(b"")
            start = listing.party_events.begin(path)

            def wait(*args, **kwargs):
                self.listener.bind.assert_not_called()
                path.write_bytes(LAN_READBACK)
                return path, start

            def change(_):
                with path.open("ab") as stream:
                    stream.write(b"Calling Party_StopParty()\n")

            self.listener.bind.side_effect = change
            with (patch.object(listing, "await_raw", side_effect=wait),
                  patch.object(listing.host_transport, "local_owner", return_value=STATE[3]),
                  self.assertRaises(ValueError)):
                listing.probe(on_lan_window=True)
            self.listener.bind.assert_called_once_with(("0.0.0.0", 0))
            self.listener.sendto.assert_not_called()

    def test_party_transition_preceding_a_valid_lan_readback(self):
        for event in (b"^7CL_ConnectParty() was called, calling Party_StopParty",
                      b"Calling PartyClient_JoinParty() PRIVATE",
                      b"Failed to retrieve session create status", b"SESSION CREATE ERROR 1",
                      b"SessionID changed as well", b"Failed to retrieve session update status",
                      b"DW session update error 1", b"EXE_ERROR_MODIFYING_SESSION"):
            with self.subTest(event=event), self.assertRaises(ValueError):
                listing.raw_window(event + b"\r\n" + LAN_READBACK, lan=True)
        benign = b"SESSION CREATE ERROR 0\nSession modify complete\n"
        self.assertTrue(listing.raw_window(benign + LAN_READBACK, lan=True))

    def test_connected_and_isolated_ports_remain_separate(self):
        table = struct.pack("<7I", 2, 0, socket.htons(3074), 98, 0, socket.htons(28960), 98)
        owner = listing.host_transport.owner_from_table
        self.assertEqual(owner(table, game_port=28960), 98)
        for port in (28964, 42):
            with self.assertRaises(ValueError):
                owner(table, game_port=port)

    def test_session_values_never_escape(self):
        result = listing.summarize(REPLY.replace(b"SECRET2", b""))
        self.assertEqual(result["session_fields"]["empty"], ["seckey"])
        self.assertNotIn("SECRET", repr(result))
        for packet in (REPLY + b"\\clients\\1", REPLY.replace(b"xxx", b"zzz"), REPLY * 20):
            self.assertEqual(listing.summarize(packet), {"result": "unrecognized_listing"})


class HostCheckTests(unittest.TestCase):
    def test_snapshot_rejects_non_rfc1918_or_bad_interface(self):
        with patch.object(listing, "os") as platform, patch.object(listing.subprocess, "run") as run:
            platform.name = "nt"
            platform.environ = {"SystemRoot": "Windows"}
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps(STATE)
            self.assertEqual(listing.snapshot(), STATE)
            for value in (("127.0.0.1", 24), ("192.0.2.1", 24), ("192.168.22.255", 24),
                          ("192.168.22.0", 24), (HOST, 32)):
                run.return_value.stdout = json.dumps((*value, *STATE[2:]))
                with self.assertRaises(ValueError):
                    listing.snapshot()
            run.return_value.returncode = 1
            with self.assertRaises(ValueError):
                listing.snapshot()
