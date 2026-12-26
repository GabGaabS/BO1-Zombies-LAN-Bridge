"""Optional Linux raw-capture check; emits synthetic traffic on loopback only."""

import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest


@unittest.skipUnless(sys.platform == "linux" and hasattr(os, "geteuid") and os.geteuid() == 0,
                     "live AF_PACKET check requires Linux root; ordinary tests use packet fixtures")
class LiveCaptureTests(unittest.TestCase):
    def test_loopback_capture_preserves_a_real_synthetic_udp_payload(self):
        try:
            with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0):
                pass
        except PermissionError:
            self.skipTest("CAP_NET_RAW is unavailable")
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root) as directory, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            trace = Path(directory) / "loopback.jsonl"
            receiver.bind(("127.77.88.99", 0))
            receiver.settimeout(2)
            payload = b"t5zr-synthetic-loopback-test\x00\xff\x80"
            process = subprocess.Popen([
                sys.executable, str(root / "tools/lan_bridge/capture.py"),
                "--interface", "lo", "--host", "127.77.88.99", "--duration", "2",
                "--max-packets", "2", "--output", str(trace),
            ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic() + 2
                while not trace.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(trace.exists(), "capture did not become ready")
                sender.sendto(payload, receiver.getsockname())
                self.assertEqual(payload, receiver.recvfrom(65535)[0])
                stdout, stderr = process.communicate(timeout=4)
                self.assertEqual(0, process.returncode, stderr)
                rows = [json.loads(line) for line in trace.read_text().splitlines()]
                datagrams = [row for row in rows if row["event"] == "datagram"]
                self.assertTrue(datagrams, stdout)
                self.assertTrue(all(base64.b64decode(row["payload_b64"]) == payload for row in datagrams))
                self.assertEqual("summary", rows[-1]["event"])
                self.assertEqual(0o600, trace.stat().st_mode & 0o777)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.communicate(timeout=3)


if __name__ == "__main__":
    unittest.main()
