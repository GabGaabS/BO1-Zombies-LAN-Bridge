"""Simulated observer and socket only."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import socket
import unittest
from unittest.mock import Mock, patch

from tools.lan_bridge import connected_control as control


class ConnectedControlTests(unittest.TestCase):
    def setUp(self):
        self.sender = Mock()
        self.sender.getsockname.return_value = ("127.0.0.1", 53821)
        self.sender.sendto.return_value = len(control.lobby.REQUEST)

    def test_one_loopback_request_no_reply_details(self):
        reply = control.lobby.RESPONSE + b' "" "PRIVATE" "frontend" "zom"'
        self.sender.recvfrom.return_value = (reply, control.TARGET)
        self.assertEqual(control.probe(self.sender), "settings_reply")
        self.sender.settimeout.assert_called_once_with(2)
        self.sender.sendto.assert_called_once_with(control.lobby.REQUEST, ("127.0.0.1", 3074))
        self.sender.recvfrom.assert_called_once_with(1025)
        self.sender.close.assert_not_called()

    def test_other_sources_and_unknown_replies(self):
        for source, expected in ((("127.0.0.1", 28960), "other_source"),
                                 (("127.0.0.2", 3074), "other_source"),
                                 (control.TARGET, "other_reply")):
            self.sender.recvfrom.return_value = (b"PRIVATE", source)
            self.assertEqual(control.probe(self.sender), expected)

    def test_no_retry_after_timeout_or_reset(self):
        for error, expected in ((socket.timeout, "timeout"), (ConnectionResetError, "port_unreachable")):
            self.sender.reset_mock()
            self.sender.recvfrom.side_effect = error
            self.assertEqual(control.probe(self.sender), expected)
            self.sender.sendto.assert_called_once()

    def test_non_loopback_or_reserved_port_rejected_before_send(self):
        for source in (("0.0.0.0", 53821), ("127.0.0.1", 0), control.TARGET, ("127.0.0.1", 28960)):
            self.sender.getsockname.return_value = source
            with self.assertRaises(ValueError):
                control.probe(self.sender)
        self.sender.sendto.assert_not_called()

    def test_explicit_flag_and_report(self):
        report = {"probe": "timeout"}
        with patch.object(control.observe_invitation, "observe", return_value=report) as observe:
            for args in ([], ["--confirm-local"]):
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    control.main(args)
            observe.assert_not_called()
            with redirect_stdout(StringIO()) as output:
                control.main(["--confirm-local-settings"])
            observe.assert_called_once_with(None, local_probe=control.probe)
            self.assertEqual(json.loads(output.getvalue()), report)
