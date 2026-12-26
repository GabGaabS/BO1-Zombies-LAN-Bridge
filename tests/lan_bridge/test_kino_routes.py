"""Exercise the offline route reader with synthetic PCAPNG headers only."""

from ipaddress import IPv4Address
import os
from pathlib import Path
from struct import pack
import subprocess
import tempfile
import unittest


READER = Path(__file__).resolve().parents[2] / "tools/lan_bridge/lan_menu/routes.ps1"


def block(kind, body):
    body += bytes(-len(body) % 4)
    size = 12 + len(body)
    return pack("<II", kind, size) + body + pack("<I", size)


def packet(src, dst, sport, dport, vlan=False):
    ethernet = bytes(12) + (b"\x81\x00\x00\x01" if vlan else b"") + b"\x08\x00"
    ipv4 = pack("!BBHHHBBH", 0x45, 0, 28, 0, 0, 64, 17, 0) + src.packed + dst.packed
    frame = ethernet + ipv4 + pack("!HHHH", sport, dport, 8, 0)
    return block(6, pack("<IIIII", 0, 0, 0, 42, len(frame)) + frame[:42])


class KinoRoutesTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows PowerShell required")
    def test_browser_round_trip_session_reply_and_empty_capture(self):
        guest, desktop = IPv4Address("192.0.2.10"), IPv4Address("192.0.2.11")
        header = block(0x0A0D0D0A, pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
        header += block(1, pack("<HHI", 1, 0, 42))
        script = READER.read_text("ascii") + f"\nRead-KinoRoutes $env:FIXTURE '{guest}' '{desktop}'"
        with tempfile.TemporaryDirectory() as temp:
            fixture = Path(temp) / "synthetic.pcapng"

            def read(*packets):
                fixture.write_bytes(header + b"".join(packets))
                result = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                    env={**os.environ, "FIXTURE": str(fixture)}, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            output = read(packet(guest, desktop, 28964, 28965), packet(desktop, guest, 28965, 28964),
                          packet(desktop, guest, 28965, 3074), packet(guest, desktop, 28964, 28965, vlan=True))
            for label in ("Recherche R vers le relais du fixe", "Reponse du relais au navigateur",
                          "Reponse du fixe au port de session", "Trames tronquees ou illisibles"):
                self.assertIn(f"{label} = 1", output.splitlines())
            self.assertIn("En-tetes UDP lus = 3", output.splitlines())
            self.assertIn("Trames observees = 4", output.splitlines())
            warning = "Aller-retour de recherche incomplet"
            self.assertNotIn(warning, output)
            empty = read()
            self.assertIn("En-tetes UDP lus = 0", empty.splitlines())
            self.assertIn(warning, empty)
            unreadable = read(packet(guest, desktop, 28964, 28965, vlan=True))
            self.assertIn("Trames observees = 1", unreadable.splitlines())
            self.assertIn("Premieres tailles en octets = 46", unreadable.splitlines())
            self.assertIn(warning, unreadable)
