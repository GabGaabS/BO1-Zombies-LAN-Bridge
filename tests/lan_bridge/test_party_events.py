import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.lan_bridge import party_events


def mode_block(bits):
    names = ("systemlink", "onlinegame", "party_host", "systemlinkparty",
             "systemlinkpartyandhost", "xblive_privatematch", "com_useRawUDP")
    readings = "".join(f'"{name}" is: "{value}^7" default: "0^7"\r\n  Domain is 0 or 1\r\n'
                       for name, value in zip(names, bits))
    return b"execing zrcheck.cfg from disk\r\n" + readings.encode()


class EventTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.log"
        self.path.write_bytes(b"partyJoinFailedWrongNetcode\n")
        self.start = party_events.begin(self.path)

    def append(self, raw):
        with self.path.open("ab") as stream:
            stream.write(raw)

    def test_frontend_readback_classifies_only_the_menu_state(self):
        for bits, mode in (("100", "systemlink"), ("001", "online"), ("101", "mixed"), ("110", "other")):
            start = party_events.begin(self.path)
            for name, value in zip(("systemlink", "splitscreen", "onlinegame"), bits):
                self.append(f']{name}\n"{name}" is: "{value}^7" default: "0^7"\r\n'
                            '  Domain is 0 or 1\n'.encode())
            self.append(b'PRIVATE\n"shortversion" is: "r5369" default: "r5369"\r\n')
            report = party_events.finish(self.path, start)
            self.assertEqual(report, {"coverage": "complete_lines", "markers": [],
                                      "console_response": True, "frontend_mode": mode})
            formation = party_events.finish_formation(self.path, start)
            self.assertEqual(formation["frontend_mode"], mode)
            self.assertEqual(formation["invitation"], "unobserved")
            self.assertFalse(formation["host_started"])

    def test_isolated_profile_cannot_select_an_arbitrary_log(self):
        root = Path(party_events.__file__).resolve().parents[2] / ".lan-bridge-local"
        self.assertEqual(party_events.lan_profile_log("kino_lan_test"),
                         root / "kino_lan_test/main/console.log")
        self.assertEqual(party_events.lan_profile_log("kino_lan_menu_test"),
                         root / "kino_lan_menu_test/mods/t5zr_link/console.log")
        self.assertEqual(party_events.lan_profile_log("kino_lan_party_test"),
                         root / "kino_lan_party_test/mods/t5zr_party/console.log")
        for value in ("", "other", "kino_lan_../../other", r"kino_lan_test\file", "kino_lan_" + "x" * 49):
            with self.assertRaises(ValueError):
                party_events.lan_profile_log(value)

    def test_t5_unknown_splitscreen_never_implies_a_complete_triplet(self):
        begin = b'execing zrfront.cfg from disk\n'
        unknown = b'Unknown command "splitscreen"\n'
        for bits, mode in (("00", "idle"), ("01", "online"), ("11", "mixed"), ("10", "lan")):
            first = f'"systemlink" is: "{bits[0]}^7" default: "0^7"\n'.encode()
            last = f'"onlinegame" is: "{bits[1]}^7" default: "0^7"\n'.encode()
            end = b'"shortversion" is: "r5369" default: "r5369"\r\n'
            for block in (begin + first + last, first + unknown + last, begin + first + unknown + last):
                start = party_events.begin(self.path)
                self.append(block + end)
                self.assertEqual(party_events.finish(self.path, start)["frontend_mode"], mode + "_split_unknown")
            for block in (first + last, begin + first + unknown * 2 + last, begin + first + b'Party_StopParty\n' + last,
                          begin + first + b'"splitscreen" is: "PRIVATE"\n' + last):
                start = party_events.begin(self.path)
                self.append(block + end)
                self.assertNotIn("frontend_mode", party_events.finish(self.path, start))

    def test_frontend_rejects_stale_incomplete_and_mixed_readbacks(self):
        first = b'"systemlink" is: "1" default: "0"\n'
        middle = b'"splitscreen" is: "0" default: "0"\n'
        last = b'"onlinegame" is: "0" default: "0"\n'
        end = b'"shortversion" is: "r123" default: "r123"\n'
        valid = first + middle + last + end
        for block in (valid[:-1], valid.replace(b'"r123"\n', b'\n'),
                      first + last + middle + end, first + middle * 2 + last + end,
                      first + middle + b'Party_StopParty\n' + last + end, first + end + middle + last + end,
                      valid + b'logfile opened\n', valid + b']systemlink\n', valid + first,
                      valid + b'Calling PartyHost_StartParty()\n', valid + b'----- FS_Startup -----\n',
                      valid + first + middle.replace(b'"0"', b'"PRIVATE"') + last + end):
            start = party_events.begin(self.path)
            self.append(block)
            self.assertNotIn("frontend_mode", party_events.finish(self.path, start))
            self.append(b'\n')

    def test_config_markers_do_not_imply_a_menu_state_or_a_session(self):
        self.append(b'PRIVATE: execing default_systemlink.cfg from fastfile\n'
                    b'execing default_systemlink.cfg from disk\n'
                    b'^2execing default_xboxlive_sp.cfg from fastfile^7\r\n')
        self.assertEqual(party_events.finish(self.path, self.start),
                         {"coverage": "complete_lines", "markers": ["online_config"]})
        self.append(b'execing default_systemlink.cfg from fastfile\n')
        self.assertCountEqual(party_events.finish(self.path, self.start)["markers"],
                              ["lan_config", "online_config"])

    def test_pc_search_only_reports_fresh_named_command_and_source(self):
        self.append(b'Unknown command "localservers"\n')
        for value, expected in ((b"0", "zero"), (b"3", "nonzero"), (b"PRIVATE", "unconfirmed")):
            start = party_events.begin(self.path)
            self.append(b'"ui_netSource" is: "' + value + b'^7" default: "1^7"\r\n'
                        b']localservers\r\nPRIVATE\r\n"shortversion" is: "r5369" default: "r5369"')
            self.assertEqual(party_events.finish_pc_search(self.path, start)["command"], "incomplete")
            self.append(b'\r\n')
            self.assertEqual(party_events.finish_pc_search(self.path, start),
                             {"coverage": "complete_lines", "command": "echo_only", "source": expected})

    def test_pc_search_rejection_restart_and_ambiguous_evidence(self):
        for text, expected in (
            (b']localservers\n^1Unknown command "localservers"', "unknown_command"),
            (b'Unknown command: localservers', "unknown_command"),
            (b']localservers\n]localservers', "ambiguous"),
            (b']localservers\n----- FS_Startup -----', "incomplete"),
            (b'PRIVATE: Unknown command "localservers"', "incomplete"),
            (b']localservers extra', "incomplete"),
        ):
            start = party_events.begin(self.path)
            self.append(text + b'\n"shortversion" is: "r5369" default: "r5369"\n')
            report = party_events.finish_pc_search(self.path, start)
            self.assertEqual(report["command"], expected)
            self.assertNotIn("PRIVATE", json.dumps(report))

    def read_port(self, reply):
        begin = party_events.begin(self.path)
        self.append(b']net_port\r\n"net_port" is: "28960^7" default: "3074^7"\r\n'
                    b'Domain is any integer from 0 to 65535\r\n]net_broadcast_port\r\n' + reply +
                    b'\r\n]shortversion\r\n"shortversion" is: "r5369^7" default: "r5369^7"\r\n')
        return party_events.broadcast_readback(self.path, begin)

    def test_broadcast_port_is_not_a_proof_of_network_activity(self):
        reply = (b'"net_broadcast_port" is: "17476^7" default: "0^7"\n'
                 b'  Domain is any integer from 0 to 65535')
        observed = self.read_port(reply)
        self.assertEqual(observed, {"coverage": "complete_lines", "status": "integer_domain",
                                    "port": 17476, "default": 0})
        self.assertEqual(self.read_port(reply.replace(b'17476', b'65536'))["status"], "invalid_port")
        self.assertEqual(self.read_port(reply.splitlines()[0])["status"], "unconfirmed_domain")
        self.assertEqual(self.read_port(reply.replace(b'any integer from 0 to 65535', b'any text'))["status"],
                         "text_domain")
        self.assertEqual(self.read_port(reply + b'\n' + reply)["status"], "ambiguous")

    def test_broadcast_port_requires_a_named_response_and_hides_text(self):
        for line, status in (
            (b'^1Unknown command "net_broadcast_port"', "unknown_command"),
            (b'Unknown command: net_broadcast_port', "unknown_command"),
            (b'Unknown command "PRIVATE"', "no_named_reply"),
            (b'PRIVATE: Unknown command "net_broadcast_port"', "no_named_reply"),
            (b'"net_broadcast_port" is: "PRIVATE" default: "0"\nDomain is any text', "text_domain"),
            (b'"net_broadcast_port" is: "PRIVATE"', "unparsed"),
            (b'net_broadcast_port "17476"', "no_named_reply"),
            (b'', "no_named_reply"),
        ):
            with self.subTest(status=status):
                result = self.read_port(line)
                self.assertEqual(result, {"coverage": "complete_lines", "status": status})

    def test_broadcast_port_ignores_old_truncated_or_restarted_log(self):
        self.read_port(b'Unknown command "net_broadcast_port"')
        start = party_events.begin(self.path)
        self.assertEqual(party_events.broadcast_readback(self.path, start),
                         {"coverage": "no_writes", "status": "incomplete"})
        self.append(b'"net_port" is: "28960" default: "3074"\nUnknown command "net_broadcast_port"\n'
                    b'"shortversion" is: "r5369" default: "r5369"')
        self.assertEqual(party_events.broadcast_readback(self.path, start)["status"], "incomplete")
        self.assertEqual(self.read_port(b'----- FS_Startup -----')["status"], "incomplete")
        self.path.write_bytes(b'other\n')
        self.assertEqual(party_events.broadcast_readback(self.path, start)["coverage"], "log_changed")

    def test_distributed_config_only_reads_the_seven_expected_flags(self):
        cfg = Path(party_events.__file__).with_name("zrcheck.cfg")
        self.assertEqual(cfg.read_bytes().splitlines(), list(party_events.MODE_DVARS))

    def test_mode_check_reports_flags_separately_from_admission(self):
        for bits, mode in (("0110011", "private_host"), ("0110010", "private_host"),
                           ("1011101", "systemlink_host"), ("1011001", "systemlink_selected"),
                           ("1000001", "systemlink_selected"), ("1111111", "systemlink_private_host"),
                           ("1111101", "systemlink_online_host"), ("1110011", "other"), ("1101111", "other")):
            with self.subTest(bits=bits):
                self.append(mode_block(bits) + b"PRIVATE\n")
                result = party_events.finish(self.path, self.start)
                self.assertEqual(result["mode_check"], {"mode": mode, "raw_udp": bits[-1] == "1"})
                self.assertEqual(result["markers"], [])
                self.assertNotIn("PRIVATE", json.dumps(result))

    def test_mode_check_never_falls_back_to_an_older_result(self):
        block = mode_block("1011101")
        for invalid in (mode_block("011"), b"execing zrcheck.cfg from",
                        block.replace(b'"onlinegame"', b'"party_host"'),
                        block.replace(b'"1^7"', b'"2^7"', 1),
                        block.replace(b'"party_host"', b']new command\n"party_host"'),
                        block.rsplit(b"\r\n", 2)[0], b"]exec zrcheck.cfg\n",
                        b"Party_StopParty\n", b"Calling PartyHost_StartParty\n",
                        b"----- FS_Startup -----\n"):
            self.assertIsNone(party_events.last_mode_check(block + invalid))

    def test_mode_check_uses_only_complete_readback_within_window(self):
        block = mode_block("1011101")
        self.append(block + b"partial")
        edge = party_events.begin(self.path)
        self.append(block + b'systemlink "1"\n' + block.split(b"\n", 1)[1])
        self.assertNotIn("mode_check", party_events.finish(self.path, edge))
        self.append(mode_block("0110011"))
        self.assertEqual(party_events.finish(self.path, edge)["mode_check"]["mode"], "private_host")
        self.assertEqual(party_events.finish(self.path, self.start, end=edge)["mode_check"]["mode"],
                         "systemlink_host")

    def test_only_new_known_tokens_are_kept(self):
        self.append(b"PRIVATE_USER Received joinParty but the party is inactive\r\n"
                    b"PRIVATE_DATA EXE_ERR_CANNOTJOININPROGRESS\r\n"
                    b"BD_INVALID_SESSION_ID_OTHER\npartyJoinFailedWrongNetcode")
        result = party_events.finish(self.path, self.start)
        self.assertCountEqual(result["markers"], ["join_received", "inactive_party", "already_running"])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_session_events_are_not_party_membership(self):
        self.append(b"secID not in keymap. PRIVATE\nhandled cookie ack. DTLS established. PRIVATE\n")
        result = party_events.finish(self.path, self.start)
        self.assertCountEqual(result["markers"], ["session_id_missing", "session_established"])
        self.assertNotIn("PRIVATE", str(result))

    def test_host_creation_is_not_console_admission(self):
        self.append(b"Calling PartyHost_StartParty()\nCalling dwCreateSession (PRIVATE)\n"
                    b"^2SESSION CREATE ERROR 0\r\ncalling XNetQosListen( ENABLE ) for session 'PRIVATE'\n"
                    b"Session modify complete\nSession modify complete\n")
        result = party_events.finish(self.path, self.start)
        self.assertCountEqual(result["markers"], ["host_start", "session_create_requested",
                              "session_create_zero", "qos_listen_requested", "session_modified"])
        self.assertNotIn("PRIVATE", json.dumps(result))
        after = party_events.begin(self.path)
        self.append(b"SESSION CREATE ERROR -734\nSESSION CREATE ERROR 0not-a-number\n"
                    b"Ignoring getInfo message because we are not the party host.\n")
        result = party_events.finish(self.path, after)
        self.assertCountEqual(result["markers"], ["session_create_nonzero", "getinfo_not_host"])
        self.assertNotIn("734", json.dumps(result))

    def test_invite_sent_does_not_confirm_admission(self):
        self.append(b"PRIVATE: Invite success\nInvite successful\nInvite success failed\n")
        self.assertEqual(party_events.finish(self.path, self.start)["markers"], [])
        self.append(b"^2Invite success^7\r\nInvite success\n")
        self.assertEqual(party_events.finish(self.path, self.start),
                         {"coverage": "complete_lines", "markers": ["invite_sent"]})
        self.append(b"Request for 1 players to join the PRIVATE\nAccepting incoming party member PRIVATE\n")
        observed = party_events.finish(self.path, self.start)
        self.assertCountEqual(observed["markers"], ["invite_sent", "host_join_request", "member_accepted"])
        self.assertNotIn("PRIVATE", json.dumps(observed))

    def test_formation_follows_fresh_complete_lines_only(self):
        self.append(b"Invite success\nRequest for 1 players to join the PRIVATE\n"
                    b"Accepting incoming party member PRIVATE\nInvite suc")
        start = party_events.begin(self.path)
        self.append(b"cess\nRequest for 1 players to join the PRIVATE\n"
                    b"Accepting incoming party member PRIVATE\n")
        def observe():
            return party_events.finish_formation(self.path, start)

        self.assertEqual(observe()["invitation"], "unobserved")
        self.append(b"Calling PartyHost_StartParty()\nCalling dwCreateSession (PRIVATE)\n"
                    b"^2Invite success^7\r\n")
        self.assertEqual(observe()["invitation"], "sent")
        self.append(b"Request for 1 players to join the PRIVATE\n"
                    b"PRIVATE: Accepting incoming party member\n"
                    b"^2Accepting incoming party member PRIVATE")
        self.assertEqual(observe()["invitation"], "requested")
        self.append(b"\r\nSession modify complete PRIVATE\n")
        self.assertEqual(observe(), {"coverage": "complete_lines", "invitation": "accepted",
                                     "host_started": True, "session_modified": True})
        self.append(b"Party_StopParty\n")
        self.assertEqual(observe(), {"coverage": "complete_lines", "invitation": "unobserved",
                                     "host_started": False, "session_modified": False})

    def test_formation_never_combines_lobbies_or_unrelated_requests(self):
        request = b"Request for 1 players to join the PRIVATE\n"
        accept = b"Accepting incoming party member PRIVATE\n"
        for interrupt in (b"Calling PartyHost_StartParty()\n", b"Calling dwCreateSession\n",
                          b"Party_StopParty\n", b"----- FS_Startup -----\n", b"logfile opened\n",
                          b"Rejecting incoming party member PRIVATE\n", b"Invite success\n",
                          b"Request for 2 players to join the PRIVATE\n", accept + request):
            with self.subTest(interrupt=interrupt):
                start = party_events.begin(self.path)
                self.append(b"Invite success\n" + request + interrupt + accept)
                self.assertEqual(party_events.finish_formation(self.path, start)["invitation"], "unobserved")

    def test_formation_preserves_coverage_and_bounds(self):
        def verify(coverage):
            self.assertEqual(party_events.finish_formation(self.path, self.start),
                             {"coverage": coverage, "invitation": "unobserved",
                              "host_started": False, "session_modified": False})
        verify("no_writes")
        self.append(b"Invite success")
        verify("no_complete_lines")
        self.append(bytes(party_events.LIMIT))
        verify("over_limit")
        self.path.rename(self.path.with_name("old.log"))
        self.path.write_bytes(b"PRIVATE\n" * 50)
        verify("log_changed")

    def test_formation_cli_only_outputs_summary_after_stop(self):
        root = self.path.parent
        log = root / "Plutonium/storage/t5/main/console.log"
        log.parent.mkdir(parents=True)
        log.write_bytes(b"PRIVATE\n")
        command = [sys.executable, "-B", party_events.__file__, "--watch-formation"]
        env = dict(os.environ, LOCALAPPDATA=str(root))
        for signal in ("STOP\n", ""):
            with subprocess.Popen(command, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as proc:
                try:
                    self.assertEqual(proc.stdout.readline(), "READY\n")
                    with log.open("ab") as stream:
                        stream.write(b"Invite success\nRequest for 1 players to join the PRIVATE\n"
                                     b"Accepting incoming party member PRIVATE\n")
                    output, err = proc.communicate(signal, timeout=5)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                self.assertEqual((proc.returncode, err), (0, ""))
                if signal:
                    self.assertEqual(json.loads(output), {"coverage": "complete_lines", "invitation": "accepted",
                                                          "host_started": False, "session_modified": False})
                else:
                    self.assertEqual(output, "")
        conflict = subprocess.run(command + ["--watch-seconds", "6"], env=env, capture_output=True, timeout=5)
        self.assertEqual(conflict.returncode, 2)

    def test_pending_address_can_lead_to_a_successful_join(self):
        self.append(b"PRIVATE: Received invite from PRIVATE\nReceived invite from \n")
        self.assertEqual(party_events.finish(self.path, self.start)["markers"], [])
        self.append(b"Received invite from PRIVATE\r\n"
                    b"Registered new address handle (not resolved) in slot PRIVATE of PRIVATE\n"
                    b"Calling PartyClient_JoinParty()\nSuccessfully joined lobby\n")
        result = party_events.finish(self.path, self.start)
        self.assertCountEqual(result["markers"],
                              ["invite_received", "address_pending", "join_attempt", "joined_lobby"])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_party_menu_scripts_do_not_imply_a_host_or_connection(self):
        self.append(b"^7execing zrlist.cfg from disk\r\nexecing zrrow.cfg from disk\r\n")
        self.assertCountEqual(party_events.finish(self.path, self.start)["markers"],
                              ["ui_list_opened", "ui_selection_changed"])
        start = party_events.begin(self.path)
        self.append(b"execing zrscan.cfg from disk\nexecing zrselect.cfg from disk\n"
                    b"execing zrjoin.cfg from disk\n")
        self.assertCountEqual(party_events.finish(self.path, start)["markers"],
                              ["ui_refresh_requested", "ui_confirmation_requested", "ui_confirm_pressed"])

    def test_party_menu_requires_a_complete_disk_execution(self):
        self.append(b"]exec zrjoin.cfg\nPRIVATE execing zrrow.cfg from disk\n"
                    b"execing zrselect.cfg from fastfile\nexecing zrlistXcfg from disk\n"
                    b"execing zrscan.cfg from disk PRIVATE\nexecing zrjoin.cfg from disk")
        self.assertEqual(party_events.finish(self.path, self.start)["markers"], [])

    def test_party_selection_is_distinct_from_request_and_admission(self):
        self.append(b"^7CL_ConnectParty() was called, calling Party_StopParty\r\n"
                    b"Setting potentialHost.addr to 192.168.10.2:28964^7\r\n")
        observed = party_events.finish(self.path, self.start)
        self.assertCountEqual(observed["markers"], ["connect_party_called", "potential_host_set"])
        self.assertNotIn("192.168.", json.dumps(observed))
        self.assertNotIn("28964", json.dumps(observed))
        start = party_events.begin(self.path)
        self.append(b"Calling PartyClient_JoinParty()\n")
        self.assertEqual(party_events.finish(self.path, start)["markers"], ["join_attempt"])
        start = party_events.begin(self.path)
        self.append(b"Accepting incoming party member PRIVATE\nSuccessfully joined lobby\n")
        self.assertCountEqual(party_events.finish(self.path, start)["markers"],
                              ["member_accepted", "joined_lobby"])

    def test_party_names_and_unformatted_messages_are_not_events(self):
        self.append(b"CL_ConnectParty()\nParty_StopParty()\n"
                    b"]echo CL_ConnectParty() was called, calling Party_StopParty\n"
                    b"Setting potentialHost.addr to %s\nSetting potentialHost.addr to \n"
                    b"Setting potentialHostXaddr to PRIVATE\n"
                    b"Setting potentialHost.addr to PRIVATE")
        self.assertEqual(party_events.finish(self.path, self.start)["markers"], [])

    def test_pending_address_and_warning_are_not_a_timeout_or_rejection(self):
        self.append(b"Registered new address handle (not resolved) in slot PRIVATE of PRIVATE\n"
                    b"dwCheckConnections() Secure socket timing out in 5 seconds. countedAddrHandle PRIVATE\n")
        self.assertCountEqual(party_events.finish(self.path, self.start)["markers"],
                              ["address_pending", "secure_socket_wait"])
        after = party_events.begin(self.path)
        self.append(b"^1dwCheckConnections() Secure socket timed out. countedAddrHandle PRIVATE\r\n"
                    b"Unable to connect to PRIVATE, aborting\n")
        self.assertEqual(party_events.finish(self.path, after),
                         {"coverage": "complete_lines", "markers": ["secure_socket_timeout"]})

    def test_room_query_is_only_preparation_and_requires_a_real_player_count(self):
        for count in (1, 2, 3, 4, 0, 5, 11, "%i"):
            start = party_events.begin(self.path)
            self.append(f"^7Asking if another party has room for {count} players\r\n".encode())
            expected = ["room_query_prepared"] if count in (1, 2, 3, 4) else []
            with self.subTest(count=count):
                self.assertEqual(party_events.finish(self.path, start),
                                 {"coverage": "complete_lines", "markers": expected})

    def test_party_reply_timeout_does_not_imply_a_socket_timeout(self):
        self.append(b"^1connect timeout after 5001ms (realtime is 8712345)\r\n")
        self.assertEqual(party_events.finish(self.path, self.start),
                         {"coverage": "complete_lines", "markers": ["party_reply_timeout"]})
        start = party_events.begin(self.path)
        self.append(b"]echo Asking if another party has room for 1 players\n"
                    b"Asking if another party has room for 1 players PRIVATE\n"
                    b"connect timeout after %ims (realtime is %i)\n"
                    b"connect timeout after 123ms\n"
                    b"PRIVATE connect timeout after 123ms (realtime is 345)\n"
                    b"connect timeout after 123ms (realtime is 345) PRIVATE\n"
                    b"connect timeout after 123ms (realtime is 345)")
        self.assertEqual(party_events.finish(self.path, start)["markers"], [])

    def test_member_join_is_neither_join_party_nor_admission(self):
        for message in (b"Received memberJoin but we are not the host.  Telling them it failed",
                        b"Got stray memberJoin message", b"Got duplicate memberJoin message from client PRIVATE"):
            start = party_events.begin(self.path)
            self.append(message + b"\r\n")
            with self.subTest(message=message):
                self.assertEqual(party_events.finish(self.path, start),
                                 {"coverage": "complete_lines", "markers": ["member_join_received"]})
        start = party_events.begin(self.path)
        self.append(b"Received memberJoin\n]echo Got stray memberJoin message\n"
                    b"Got duplicate memberJoin message from clientele\n")
        self.assertEqual(party_events.finish(self.path, start)["markers"], [])

    def test_quiet_and_unrelated_are_different(self):
        self.assertEqual(party_events.finish(self.path, self.start), {"coverage": "no_writes"})
        self.append(b"unrelated log update\n")
        self.assertEqual(party_events.finish(self.path, self.start),
                         {"coverage": "complete_lines", "markers": []})

    def test_admission_diagnostics_keep_only_categories(self):
        self.append(b"Rejecting incoming party member because the party has no open public slots\n"
                    b"Incompatible party net code (we are 3141, they have 3145), rejecting player\n"
                    b"Accepting incoming party member PRIVATE\n"
                    b"Successfully joined party!\nError converting net address 192.168.10.3\n"
                    b"Acceptinvite async successful, joining session..\n"
                    b"Calling PartyClient_JoinParty()\n")
        result = party_events.finish(self.path, self.start)
        self.assertCountEqual(result["markers"], ["no_public_slot", "member_rejected", "wrong_netcode",
                                                   "member_accepted", "joined_lobby", "address_error",
                                                   "invite_accepted", "join_attempt"])
        for value in ("192.168.", "PRIVATE", "3145", "3141"):
            self.assertNotIn(value, json.dumps(result))

    def test_split_line_and_truncated_file(self):
        self.append(b"old partial line ")
        start = party_events.begin(self.path)
        self.append(b"partyJoinFailedWrongNetcode\n")
        self.assertEqual(party_events.finish(self.path, start)["coverage"], "no_complete_lines")
        self.path.write_bytes(b"new\n")
        self.assertEqual(party_events.finish(self.path, start)["coverage"], "log_changed")

    def test_server_redirect_is_not_membership(self):
        self.append(b"Received joinParty from PRIVATE. Telling them to join\nXBOXLIVE_CANTJOINSESSION\n")
        self.assertCountEqual(party_events.finish(self.path, self.start)["markers"],
                              ["join_received", "server_redirect", "session_error"])

    def test_control_and_console_exchange_are_separate(self):
        self.append(b'shortversion "r1234"\nReceived connectReq! Sending response...\n')
        self.assertNotIn("console_response", party_events.finish(self.path, self.start))
        self.append(b'^7"shortversion" is: "r1234^7" default: "r1234^7"\nReceived join')
        edge = party_events.begin(self.path)
        self.append(b"Party from PRIVATE\nReceived a packet with invalid security ID. Dropping.\n"
                    b"Security ID is not registered. PRIVATE\nReceived bad_security_id error reset from PRIVATE.\n")
        before = party_events.finish(self.path, self.start, end=edge)
        after = party_events.finish(self.path, edge)
        self.assertEqual(before, {"coverage": "complete_lines", "markers": ["direct_received"],
                                  "console_response": True})
        self.assertCountEqual(after["markers"], ["session_id_rejected", "session_id_unregistered",
                                                  "session_reset_received"])
        self.assertNotIn("PRIVATE", json.dumps(after))
        self.assertNotIn("1234", json.dumps(before))
        self.path.write_bytes(b"x\n")
        self.assertEqual(party_events.finish(self.path, self.start, end=edge)["coverage"], "log_changed")

    def test_console_trial_does_not_infer_session_reads_from_host_checks(self):
        self.append(b"^7Received connectReq from PRIVATE\r\n" * 7 +
                    b"Received connectRequest\nReceived connectReq")
        for checks in (0, 3, 7, 9):
            with self.subTest(checks=checks):
                result = party_events.finish_console_trial(self.path, self.start, checks)
                self.assertEqual(result, {"coverage": "complete_lines", "host_checks_ok": checks,
                                          "unattributed_connect_req_lines": 7, "markers": []})
        self.assertEqual(party_events.finish(self.path, self.start)["markers"], ["direct_received"])
        start = party_events.begin(self.path)
        self.append(b" from PRIVATE\nReceived joinParty from PRIVATE\n")
        self.assertEqual(party_events.finish_console_trial(self.path, start, 1),
                         {"coverage": "complete_lines", "host_checks_ok": 1,
                          "unattributed_connect_req_lines": 0, "markers": ["join_received"]})

    def test_console_trial_distinguishes_missing_log_data_from_zero_control_lines(self):
        for chunk, coverage in ((b"", "no_writes"), (b"Received connectReq", "no_complete_lines"),
                                (bytes(party_events.LIMIT + 1), "over_limit")):
            start = party_events.begin(self.path)
            self.append(chunk)
            with self.subTest(coverage=coverage):
                self.assertEqual(party_events.finish_console_trial(self.path, start, 7),
                                 {"coverage": coverage, "host_checks_ok": 7,
                                  "unattributed_connect_req_lines": None, "markers": []})

    def test_plutonium_direct_messages_are_not_party_joins(self):
        self.append(b"Received connectReq from 'PRIVATE', sending connectRes\nReceived connectRes!\n"
                    b"Received connectResponse\nReceived connectRequest\n")
        self.assertCountEqual(party_events.finish(self.path, self.start)["markers"],
                              ["direct_received", "direct_reply"])

    def test_mod_info_is_neither_a_download_nor_lobby_admission(self):
        self.append(b"Received connectReq! Sending response...\nReceived mod dl info! Sending response...\n")
        self.assertCountEqual(party_events.finish(self.path, self.start)["markers"],
                              ["direct_received", "mod_info_requested"])
        start = party_events.begin(self.path)
        self.append(b"Received connectRes!\nReceived mod dl info response!\n")
        self.assertCountEqual(party_events.finish(self.path, start)["markers"],
                              ["direct_reply", "mod_info_received"])
        start = party_events.begin(self.path)
        self.append(b"Received malformed mod dl info packet\nfs_game mismatch: PRIVATE\n")
        self.assertEqual(party_events.finish(self.path, start)["markers"], ["mod_mismatch"])

    def test_guest_error_does_not_imply_a_party_request(self):
        self.append(b"Received connectRes!\nReceived mod dl info response!\n"
                    b"Connecting to the server now!\nImpossible de rejoindre une partie en cours.\n")
        self.assertCountEqual(party_events.finish(self.path, self.start)["markers"],
                              ["direct_reply", "mod_info_received", "already_running"])

    def test_no_unbounded_read_or_raw_output(self):
        self.append(bytes(party_events.LIMIT + 1))
        self.assertEqual(party_events.finish(self.path, self.start), {"coverage": "over_limit"})
        missing = self.path.with_name("missing.log")
        self.assertIsNone(party_events.begin(missing))
        self.assertEqual(party_events.finish(missing, self.start), {"coverage": "unavailable"})
