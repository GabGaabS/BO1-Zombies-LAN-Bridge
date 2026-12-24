"""Offline tests for the standalone System Link menu."""

import os
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from tools.lan_bridge.lan_menu import build, run, status


class LanMenuTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_party_cmd_only_accepts_the_console_switch(self):
        source = (run.HERE.parents[2] / "Kino-Party.cmd").read_text(encoding="ascii")
        # Exercise the actual Windows argument handling without invoking Python or BO1.
        self.assertEqual(source.count("python -B -u "), 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Kino-Party.cmd"
            path.write_text(source.replace("python -B -u ", "echo "), encoding="ascii")
            for args, code in (([], 0), (["--interactive-console"], 0),
                               (["--unknown"], 2), (["--interactive-console", "extra"], 2)):
                with self.subTest(args=args):
                    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", path.name, *args],
                                            cwd=tmp, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, code)
                    if code == 0:
                        self.assertEqual(result.stdout.split()[1:], ["--install", "--launch", "--party", *args])
                    else:
                        self.assertEqual(result.stdout.strip(), "")

    def test_interactive_console_requires_launch_and_party(self):
        cases = ([], ["--launch"], ["--party"], ["--install", "--party"],
                 ["--launch", "--search-probe"], ["--pack-portable", "unused.zip"])
        with patch("sys.stderr") as errors, patch.object(run, "os") as system:
            for args in cases:
                with self.subTest(args=args), self.assertRaises(SystemExit) as exc:
                    run.main(["--interactive-console", *args])
                self.assertEqual(exc.exception.code, 2)
                self.assertIn("--interactive-console exige --launch --party", errors.write.call_args.args[0])
            system.environ.__getitem__.assert_not_called()

    def test_party_console_is_opt_in_and_does_not_change_game_arguments(self):
        with (tempfile.TemporaryDirectory() as tmp, patch.object(run, "os") as system,
              patch.object(run, "subprocess") as process, patch.object(run, "check_ports"),
              patch.object(run, "suspend_wsl") as suspend, patch.object(run, "watch", return_value=0) as watch,
              patch.object(run, "prepare_profile", return_value=Path(tmp) / "profile") as prepare,
              patch.object(run.secrets, "token_hex", return_value="1234abcd"), patch("builtins.print")):
            system.name = "nt"
            system.environ = {"LOCALAPPDATA": tmp}
            root = Path(tmp) / "Plutonium"
            (root / "bin").mkdir(parents=True)
            (root / "bin/plutonium-bootstrapper-win32.exe").touch()
            (Path(tmp) / "BlackOps.exe").touch()
            args = ["--game", tmp, "--launch", "--party"]
            self.assertEqual(run.main([*args, "--install"]), 0)
            launch = process.Popen.call_args.args[0]
            self.assertNotIn("-raw-console", launch)
            process.Popen.assert_called_once_with(
                launch, cwd=root, creationflags=process.CREATE_NO_WINDOW,
                stdin=process.DEVNULL, stdout=process.DEVNULL, stderr=process.DEVNULL)
            suspend.assert_not_called()
            for extra in ([], ["--wsl-start", "192.168.22.23", "172.20.21.1"]):
                process.Popen.reset_mock()
                watch.reset_mock()
                self.assertEqual(run.main([*args, "--interactive-console", *extra]), 0)
                process.Popen.assert_called_once_with(launch, cwd=root, creationflags=process.CREATE_NEW_CONSOLE)
                process.Popen.return_value.stdin.write.assert_not_called()
                watch.assert_called_once_with(process.Popen.return_value, prepare.return_value / run.PARTY / "console.log",
                                              observer=suspend.return_value if extra else None,
                                              party=True, search_probe=False)
            suspend.assert_called_once_with(prepare.return_value, "192.168.22.23", "172.20.21.1")

    def test_host_feedback_keeps_order_and_never_echoes_a_player(self):
        seen = set()
        data = b"execing zrrow.cfg from disk\nReceived joinParty PRIVATE\nAccepting incoming party member"
        self.assertEqual(list(run.new_host_events(data, seen)), [run.HOST_EVENTS["join_received"]])
        data += b" PRIVATE\nReceived joinParty PRIVATE\n"
        self.assertEqual(list(run.new_host_events(data, seen)), [run.HOST_EVENTS["member_accepted"]])
        self.assertEqual(list(run.new_host_events(data, seen)), [])

    def test_party_stages_are_distinct_and_redacted_on_the_host(self):
        data = (b"Asking if another party has room for 1 players\n"
                b"connect timeout after 5010ms (realtime is 8712345)\r\n"
                b"Received joinParty PRIVATE\nRequest for 1 players to join the PRIVATE\n"
                b"Got duplicate memberJoin message from client PRIVATE\n")
        labels = ["room_query_prepared", "party_reply_timeout", "join_received",
                  "host_join_request", "member_join_received"]
        seen = set()
        messages = list(run.new_host_events(data, seen))
        self.assertEqual(messages, [run.HOST_EVENTS[name] for name in labels])
        self.assertEqual(set(labels), seen)
        self.assertEqual(list(run.new_host_events(data, seen)), [])
        for value in ("PRIVATE", "5010", "8712345"):
            self.assertNotIn(value, "".join(messages))

    def test_party_join_is_reachable_only_through_manual_confirmation(self):
        zone = build.build(party=True)
        self.assertEqual(zone, build.build(party=True))
        data = zlib.decompress(zone[12:])
        self.assertEqual(len(zone) % 64, 0)
        self.assertEqual(struct.unpack_from("<I", data)[0], len(data) - 36)
        self.assertGreater(struct.unpack_from("<I", data, 24)[0], len(data))
        self.assertEqual(struct.unpack_from("<I", data, 64)[0], 6)
        preview = build.browser_menu(after_refresh=False)
        results = build.browser_menu(after_refresh=True)
        self.assertIn(preview, data)
        self.assertIn(results, data)
        self.assertNotIn(b"doubleClick", preview)
        self.assertNotIn(b"uiScript", preview)
        self.assertIn(struct.pack("<III", ord("r"), build.INLINE, 0) +
                      build.script(b"open t5zr_refresh ;"), preview)
        self.assertIn(struct.pack("<III", ord("c"), build.INLINE, 0) +
                      build.script(b"open t5zr_confirm ;"), results)
        self.assertIn(b"nombre de serveurs", results)
        self.assertNotIn(b"JoinServer", results)
        for screen in (preview, results):
            self.assertIn(b"unbind F7", screen)
        for token in (b"'test'", b"doubleClick", b"onListboxSelectionChange", b"zrrow.cfg", b"browser\0"):
            self.assertNotIn(token, data)
        self.assertEqual(data.count(b"uiScript RefreshServers"), 1)
        self.assertIn(b"setdvar ui_netSource 0 ; uiScript RefreshServers", data)
        self.assertEqual(data.count(b"uiScript JoinServer"), 1)
        key = struct.pack("<III", ord("y"), build.INLINE, 0)
        self.assertIn(key + build.script(b'exec "exec zrjoin.cfg" ; close self ; uiScript JoinServer ;'), data)
        for token in (b"CL_ConnectParty", b"connect ", b"exec \"map ", b"onlinegame", b"globalservers"):
            self.assertNotIn(token, data)
        with self.assertRaises(ValueError):
            build.build(party=True, search_probe=True)

    def test_browser_from_lobby_is_guest_only_and_does_not_reopen_itself(self):
        normal, original = run.profile_files(party=True)
        bindings, cfg = run.profile_files(party=True, from_lobby=True)
        self.assertNotIn("zrread.cfg", original)
        self.assertEqual(cfg["zrread.cfg"], original["zrfront.cfg"])
        self.assertEqual(cfg["zrfront.cfg"].splitlines(),
                         [b"exec zrread.cfg", b"openmenu menu_systemlink"])
        self.assertEqual(bindings, normal.replace(b"exec zrfront.cfg", b"exec zrread.cfg"))
        for name in ("zrscan.cfg", "zrlist.cfg", "zrback.cfg"):
            self.assertIn(b"exec zrread.cfg", cfg[name])
        for raw in [bindings, *cfg.values()]:
            for command in (b"exec zrfront.cfg", b"JoinServer", b"RefreshServers", b"xstartpartyhost"):
                self.assertNotIn(command, raw)
        with self.assertRaises(ValueError):
            run.profile_files(from_lobby=True)
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            run.main(["--party", "--from-lobby", "--launch"])

    def test_party_profile_only_arms_refresh_in_the_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run.ensure_menu(root / run.PARTY, True, party=True)
            with self.assertRaises(ValueError):
                run.ensure_menu(root / run.PARTY, True)
            profile = run.prepare_profile(root, party=True)
            argv = run.command(root, root / "Black Ops", profile, party=True)
            self.assertEqual(argv[argv.index("fs_game") + 1], "mods/t5zr_party")
            self.assertEqual(argv[argv.index("cl_allowDownload") + 1], "0")
            self.assertIn("-lan", argv)
            self.assertNotIn("+map", argv)
            self.assertNotIn("+connect", argv)
            for folder in (profile / "main", profile / run.PARTY):
                cfg = {f.stem: f.read_bytes() for f in folder.glob("*.cfg")}
                self.assertNotIn(b"F7", cfg["zrinit"])
                self.assertNotIn(b"F5", cfg["zrinit"])
                self.assertIn(b"bind F5 ", cfg["zrparty"])
                self.assertIn(b'bind F7 "openmenu t5zr_refresh"', cfg["zrlist"])
                self.assertTrue(cfg["zrscan"].startswith(b"unbind F7"))
                self.assertIn(b"ui_lastServerRefresh_0", cfg["zrscan"])
                self.assertNotIn(b"ui_lastServerRefresh_0", cfg["zrfront"])
                self.assertIn(b"mapname\r\nparty_joinInProgressAllowed\r\nsv_hostname\r\n", cfg["zrfront"])
                self.assertEqual(cfg["zrfront"].splitlines()[-len(run.HOST_READBACK):], list(run.HOST_READBACK))
                for name in run.HOST_READBACK:
                    self.assertRegex(name, rb"^[a-zA-Z0-9_]+$")
                    self.assertNotIn(name, run.profile_files(party=True)[1]["zrfront.cfg"].splitlines())
                self.assertIn(b"unbind F7", cfg["zrback"])
                for tag in ("zrselect", "zrrow", "zrjoin"):
                    self.assertEqual(cfg[tag].strip(), b"ui_netSource")

    def test_isolated_search_probe_has_no_join_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run.ensure_menu(root / run.SEARCH, True, search_probe=True)
            profile = run.prepare_profile(root, search_probe=True)
            args = run.command(root, root / "Black Ops", profile, search_probe=True)
            self.assertEqual(args[args.index("fs_game") + 1], "mods/t5zr_scan")
            self.assertFalse((root / run.MOD).exists())
            zone = (root / run.SEARCH / "mod.ff").read_bytes()
            body = zlib.decompress(zone[12:])
            self.assertIn(b"setdvar ui_netSource 0", body)
            self.assertEqual(body.count(b"uiScript RefreshServers"), 1)
            self.assertNotIn(b"JoinServer", body)
            for folder in (profile / "main", profile / run.SEARCH):
                self.assertIn(b"ui_lastServerRefresh_0", (folder / "zrfront.cfg").read_bytes())
                self.assertIn(b"openmenu t5zr_refresh", (folder / "zrinit.cfg").read_bytes())
                self.assertTrue((folder / "zrscan.cfg").read_bytes().startswith(b"unbind F7"))

    def test_only_our_two_menus_and_native_actions(self):
        zone = build.build()
        self.assertEqual(zone, build.build())
        self.assertEqual(len(zone) % 64, 0)
        self.assertEqual(zone[:12], b"IWffu100\xd9\x01\x00\x00")
        stream = zlib.decompressobj()
        data = stream.decompress(zone[12:])
        self.assertTrue(stream.eof)
        self.assertEqual(stream.unused_data.strip(b"\0"), b"")
        size, _, _, _, _, _, reserved, _, _ = struct.unpack_from("<9I", data)
        self.assertEqual(size, len(data) - 36)
        self.assertGreater(reserved, size)
        # One inline MenuList with two menus and no script strings.
        ptr = 0xffffffff
        self.assertEqual(struct.unpack_from("<9I", data, 36), (0, 0, 1, ptr, 21, ptr, ptr, 2, ptr))
        self.assertEqual(data[72:83], b"ui/mod.txt\0")
        self.assertEqual(data[83:91], b"\xff" * 8)
        self.assertEqual(data[491:500], b"t5zr_lan\0")
        for token in (b"open systemlink_flyout", b"setdvar zombiemode 1", b"setdvar systemlink 1",
                      b"menu_systemlink_lobby\0", b"onESC\0", b"xstopparty", b"Kino der Toten"):
            self.assertIn(token, data)
        for token in (b"onlinegame", b"main_online", b"connect ", b"exec \"map ", b"sv_cheats"):
            self.assertNotIn(token, data)

    def test_install_is_idempotent_and_refuses_extra_or_modified_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / run.MOD
            with self.assertRaises(ValueError):
                run.ensure_menu(dest, False)
            self.assertFalse(dest.exists())
            run.ensure_menu(dest, True)
            run.ensure_menu(dest, False)
            run.ensure_menu(dest, True)
            extra = dest / "config.cfg"
            extra.write_bytes(b"personal")
            with self.assertRaises(ValueError):
                run.ensure_menu(dest, True)
            self.assertEqual(extra.read_bytes(), b"personal")
            extra.unlink()
            target = dest / "mod.ff"
            target.write_bytes(b"another mod")
            with self.assertRaises(ValueError):
                run.ensure_menu(dest, True)
            self.assertEqual(target.read_bytes(), b"another mod")

    def test_launch_is_lan_only_without_joining_or_starting_a_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = run.prepare_profile(root)
            self.assertNotEqual(run.prepare_profile(root), profile)
            args = run.command(root, root / "Black Ops", profile)
            self.assertIn("-lan", args)
            self.assertEqual(args[args.index("fs_homepath") + 1], str(profile))
            self.assertEqual(args[args.index("fs_game") + 1], "mods/t5zr_link")
            self.assertEqual(args[args.index("cl_allowDownload") + 1], "0")
            self.assertNotIn("onlinegame", args)
            self.assertNotIn("+map", args)
            for directory in (profile / "main", profile / run.MOD):
                self.assertEqual((directory / "zrfront.cfg").read_bytes().splitlines(),
                                 [b"logfile 2", *status.ORDER])
                self.assertEqual((directory / "zrinit.cfg").read_bytes().splitlines(),
                                 [b'bind F6 "exec zrfront.cfg"', b'bind F8 "exec zrback.cfg"',
                                  b'bind F9 "openmenu t5zr_lan"'])
                self.assertEqual((directory / "zrback.cfg").read_bytes().splitlines(),
                                 [b"xstopparty", b"reloadmenus", b"exec zrfront.cfg"])
            with self.assertRaises(ValueError):
                run.command(root, root / "unsafe;path", profile)
