import contextlib
import errno
import importlib.util
import io
import json
from pathlib import Path
import socket
import unittest
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parents[2] / "tools" / "lan_bridge" / "check.py"
SPEC = importlib.util.spec_from_file_location("lan_bridge_check", MODULE_PATH)
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


class EnvironmentTests(unittest.TestCase):
    def test_memory_uses_available_not_total(self):
        with mock.patch.object(check.Path, "read_text", return_value="MemTotal: 8192 kB\nMemAvailable: 456 kB\n"):
            self.assertEqual(check._available_memory(), 456 * 1024)
        with mock.patch.object(check.Path, "read_text", side_effect=FileNotFoundError):
            self.assertIsNone(check._available_memory())

    def test_permission_denied_is_a_fact_not_a_failure(self):
        with mock.patch.object(check.platform, "system", return_value="Linux"), \
                mock.patch.object(check.socket, "AF_PACKET", 17, create=True), \
                mock.patch.object(check.socket, "socket", side_effect=PermissionError(errno.EPERM, "not permitted")):
            result = check._raw_socket_check()
        self.assertEqual(result["status"], "permission_denied")

    def test_raw_check_subscribes_to_no_protocol_and_closes(self):
        with mock.patch.object(check.platform, "system", return_value="Linux"), \
                mock.patch.object(check.socket, "AF_PACKET", 17, create=True), \
                mock.patch.object(check.socket, "socket") as factory:
            self.assertEqual(check._raw_socket_check()["status"], "allowed")
        factory.assert_called_once_with(17, socket.SOCK_RAW, 0)
        factory.return_value.__exit__.assert_called_once()
        factory.return_value.send.assert_not_called()
        factory.return_value.recv.assert_not_called()

    def test_non_linux_does_not_attempt_raw_socket(self):
        with mock.patch.object(check.platform, "system", return_value="Windows"), \
                mock.patch.object(check.socket, "socket") as factory:
            self.assertEqual(check._raw_socket_check()["status"], "unsupported")
        factory.assert_not_called()

    def test_collect_is_portable_without_privileged_calls(self):
        with mock.patch.object(check, "_raw_socket_check", return_value={"status": "unsupported"}), \
                mock.patch.object(check, "_available_memory", return_value=None), \
                mock.patch.object(check.os, "getloadavg", side_effect=OSError, create=True), \
                mock.patch.object(check.socket, "if_nameindex", side_effect=OSError, create=True):
            result = check.collect_environment()
        self.assertIsNone(result["cpu"]["load_1_5_15_minutes"])
        self.assertIsNone(result["interfaces"])
        self.assertNotIn("udp_bind", result)
        self.assertIn("free_bytes", result["disk"])

    def test_currently_occupied_udp_port_is_reported(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as occupied:
            occupied.bind(("127.0.0.1", 0))
            port = occupied.getsockname()[1]
            self.assertFalse(check._check_bind(port)["available"])
        self.assertTrue(check._check_bind(port)["available"])

    def test_invalid_ports_rejected_before_socket_use(self):
        for port in (0, -1, 65536, True, "3074"):
            with self.subTest(port=port), self.assertRaises(ValueError):
                check.collect_environment(port)

    def test_json_cli_is_valid_and_missing_capture_permission_is_success(self):
        output = io.StringIO()
        fixture = {"capture": {"raw_socket": {"status": "permission_denied"}}}
        with mock.patch.object(check, "collect_environment", return_value=fixture), contextlib.redirect_stdout(output):
            self.assertEqual(check.main(["--json"]), 0)
        self.assertEqual(json.loads(output.getvalue()), fixture)


if __name__ == "__main__":
    unittest.main()
