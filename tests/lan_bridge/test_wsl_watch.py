"""Offline guard observations. No game, PowerShell process or network calls."""

from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock, patch

from tools.lan_bridge.lan_menu import run


class WslWatchTest(unittest.TestCase):
    def observe(self, running, outcome, game_code=0):
        client = Mock(returncode=game_code)
        client.poll.side_effect = [None, None, game_code] if running else [game_code]
        observer = Mock()
        observer.poll.return_value = outcome if running else None
        if isinstance(outcome, Exception):
            observer.wait.side_effect = outcome
        else:
            observer.wait.return_value = outcome
        output = StringIO()
        with redirect_stdout(output), patch.object(run.status, "read_tail", return_value=b""):
            result = run.watch(client, Path("mock"), observer=observer)
        observer.wait.assert_called_once_with(timeout=200)
        return result, output.getvalue()

    def test_report_during_game_only_once(self):
        code, output = self.observe(True, 0)
        self.assertEqual(code, 0)
        self.assertEqual(output.count("Carte WSL réactivée"), 1)
        self.assertLess(output.index("Carte WSL réactivée"), output.index("Client LAN fermé"))

    def test_fast_exit_still_waits_and_preserves_game_failure(self):
        code, output = self.observe(False, 0, game_code=7)
        self.assertEqual(code, 7)
        self.assertLess(output.index("Client LAN fermé"), output.index("Carte WSL réactivée"))
        self.assertIn("Vérification du rétablissement", output)

    def test_restored_without_three_bindings_is_distinct(self):
        code, output = self.observe(False, 2)
        self.assertNotEqual(code, 0)
        self.assertIn("Carte WSL réactivée", output)
        self.assertIn("3074 ne sont pas confirmées", output)

    def test_readback_failure_or_timeout_never_claim_success(self):
        for outcome in (1, 23, subprocess.TimeoutExpired("observer", 200)):
            with self.subTest(outcome=outcome):
                code, output = self.observe(False, outcome)
                self.assertNotEqual(code, 0)
                self.assertIn("Rétablissement non confirmé", output)
                self.assertNotIn("Carte WSL réactivée", output)

    def test_only_exact_live_pause_allows_launch(self):
        for signal, code, accepted in [(b"WSL_DOWN\r\n", None, True), (b"", 1, False),
                                       (b"other\n", 0, False), (b"WSL_DOWN\n", 2, False)]:
            with self.subTest(signal=signal, code=code):
                guard = Mock(stdout=BytesIO(signal))
                guard.poll.return_value = guard.wait.return_value = code
                with patch.dict(run.os.environ, {"ProgramFiles": "fake"}), redirect_stdout(StringIO()), \
                        patch.object(run.subprocess, "Popen", return_value=guard) as start:
                    args = (Path("kino_lan_party_a1234567"), "192.168.22.23", "172.20.21.1")
                    if accepted:
                        self.assertIs(run.suspend_wsl(*args), guard)
                        guard.wait.assert_not_called()
                    else:
                        with self.assertRaises(ValueError):
                            run.suspend_wsl(*args)
                    script = start.call_args.args[0][-1]
                    self.assertLess(script.index("WSL_DOWN"), script.index("$guard.WaitForExit"))
                    self.assertIn("$_.InterfaceGuid -eq $adapter.InterfaceGuid", script)
                    self.assertIn("$_.IPAddress -eq $env:ZR_VIRTUAL", script)
                    self.assertIn("$_.AddressState -eq 'Preferred'", script)

    def test_no_guard_no_status_or_side_effects(self):
        client = Mock(returncode=0)
        client.poll.return_value = 0
        output = StringIO()
        with redirect_stdout(output), patch.object(run.subprocess, "Popen") as start:
            self.assertEqual(run.watch(client, Path("mock")), 0)
            start.assert_not_called()
        self.assertNotIn("WSL", output.getvalue())


if __name__ == "__main__":
    unittest.main()
