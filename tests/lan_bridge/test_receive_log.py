"""Use synthetic bytes only. No network service or real inbox required."""

from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.lan_bridge.lan_menu import receive_log as receiver


PROFILE = "a" * 32
DATA = b"private\x00\xff\r\n"
DIGEST = sha256(DATA).hexdigest()


def command(data=DATA, profile=PROFILE, kind="party"):
    return f"kino-v1 {kind} {profile} {len(data)} {sha256(data).hexdigest()}"


class WireTests(unittest.TestCase):
    def test_strict_header(self):
        for kind in ("party", "portable"):
            self.assertEqual(receiver.parse(command(kind=kind)),
                             (f"{kind}-{PROFILE}.log", len(DATA), DIGEST))
        invalid = ["", "sh", command() + "\n", command() + " extra", command(kind="other"),
                   command(profile="../" + PROFILE), command(profile=PROFILE.upper()),
                   command(profile="0" * 31), command().replace(DIGEST, DIGEST.upper())]
        for size in ("0", "01", "-1", "16777217", "999999999", "+42"):
            invalid.append(f"kino-v1 party {PROFILE} {size} {DIGEST}")
        for header in invalid:
            with self.subTest(header=header), self.assertRaises(ValueError):
                receiver.parse(header)

    def test_exact_body_and_eof(self):
        self.assertEqual(receiver.payload(BytesIO(DATA), len(DATA), DIGEST), DATA)
        for bad in (DATA[:-1], DATA + b"x", DATA.upper()):
            with self.assertRaises(ValueError):
                receiver.payload(BytesIO(bad), len(DATA), DIGEST)


@unittest.skipUnless(sys.platform.startswith("linux"), "Debian directory lock and file descriptors")
class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.inbox = self.root / "inbox"
        self.target = self.inbox / f"party-{PROFILE}.log"
        inbox = patch.object(receiver, "INBOX", self.inbox)
        inbox.start()
        self.addCleanup(inbox.stop)

    def send(self, data=DATA, profile=PROFILE):
        return receiver.receive(command(data, profile), BytesIO(data))

    def test_duplicate_growth_and_reset(self):
        self.assertEqual(self.send(), DIGEST)
        self.assertEqual(stat.S_IMODE(self.inbox.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        initial = self.target.stat()
        self.send()
        self.assertEqual(self.target.stat().st_ino, initial.st_ino)
        self.assertEqual(self.target.stat().st_mtime_ns, initial.st_mtime_ns)
        self.send(DATA + b"more")
        self.assertNotEqual(initial.st_ino, self.target.stat().st_ino)
        for bad in (DATA, DATA.upper() + b"more data"):
            with self.assertRaises(ValueError):
                self.send(bad)
        self.send(b"reset", "b" * 32)
        self.assertEqual(self.target.read_bytes(), DATA + b"more")

    def test_quota_and_write_failure_leave_prior_snapshot(self):
        self.send()
        for limit, value in (("MAX_FILES", 1), ("MAX_TOTAL", len(DATA))):
            with patch.object(receiver, limit, value):
                self.send()
                with self.assertRaises(ValueError):
                    self.send(b"x", "d" * 32)
        with patch.object(os, "replace", side_effect=OSError), self.assertRaises(OSError):
            self.send(DATA + b"more")
        self.assertEqual(list(self.inbox.iterdir()), [self.target])
        self.assertEqual(self.target.read_bytes(), DATA)

    def test_links_and_open_permissions_are_refused(self):
        other = self.root / "elsewhere"
        other.mkdir(mode=0o700)
        self.inbox.symlink_to(other)
        with self.assertRaises(OSError):
            self.send()
        self.inbox.unlink()
        self.inbox.mkdir()
        self.inbox.chmod(0o755)
        with self.assertRaises(ValueError):
            self.send()
        self.inbox.chmod(0o700)
        source = other / "private"
        source.write_bytes(DATA)
        source.chmod(0o600)
        self.target.symlink_to(source)
        with self.assertRaises(ValueError):
            self.send()
        self.target.unlink()
        self.target.hardlink_to(source)
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(source.read_bytes(), DATA)

    def test_isolated_program_prints_only_receipt_or_refusal(self):
        script = self.root / "receive_log.py"
        script.write_bytes(Path(receiver.__file__).read_bytes())
        for header, body, code, reply in (
            ("id", DATA, 1, "REFUSED"), (command(), DATA + b"x", 1, "REFUSED"),
            (command(), DATA, 0, "OK " + DIGEST), (command(), DATA, 0, "OK " + DIGEST)
        ):
            result = subprocess.run([sys.executable, "-I", "-B", str(script)], input=body,
                                    env={"SSH_ORIGINAL_COMMAND": header}, timeout=5, capture_output=True)
            self.assertEqual(result.returncode, code)
            self.assertEqual(result.stdout, (reply + "\n").encode())
            self.assertEqual(result.stderr, b"")
        self.assertEqual(self.target.read_bytes(), DATA)
