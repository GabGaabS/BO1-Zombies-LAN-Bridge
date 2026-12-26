import hashlib
import io
import os
from pathlib import Path
import stat
import unittest
from unittest.mock import MagicMock, Mock, patch

from tools.lan_bridge.lan_menu import send_pack as pack


HOST = "192.168.22.23"
GUEST = "192.168.22.99"
ZIP = "Kino-Portable-Debian-v3.zip"
COUNTER = "Kino-Compteur.cmd"
DATA = b"fixture only"


class TransferTests(unittest.TestCase):
    def test_receiver_keeps_the_verified_path_without_running_the_file(self):
        command = pack.receiver(HOST, GUEST, "Kino-Trajet.ps1", "pin", "digest")
        self.assertTrue(command.startswith("$KinoFichier=$null;"))
        self.assertIn("Get-FileHash -LiteralPath $f -Algorithm SHA256 -ErrorAction Stop", command)
        self.assertLess(command.index("throw 'SHA256"), command.index("$KinoFichier=$h.Path"))
        self.assertTrue(command.endswith("'Fichier verifie    '+$KinoFichier"))

    def test_route_check_has_only_fixed_templates_and_private_addresses(self):
        body = pack.route_script(HOST, GUEST)
        self.assertIn(b"function Read-KinoRoutes(", body)
        self.assertIn(("$guestIP = '" + GUEST + "'").encode(), body)
        self.assertIn(("$hostIP = '" + HOST + "'").encode(), body)
        self.assertIn(b"--pkt-size 42", body)
        self.assertIn(b"--comp nics", body)
        self.assertIn(b"--log-mode circular", body)
        self.assertIn(b"$defaultLog = Join-Path $temp 'PktMon.etl'", body)
        self.assertLess(body.index(b"Push-Location -LiteralPath $temp"), body.index(b"& $pm start"))
        self.assertIn(b"if ($logs.Count -ne 1)", body)
        self.assertIn(b"foreach ($file in $etl,$defaultLog,$pcap)", body)
        self.assertNotIn(b"__ROUTES_FUNCTION__", body)
        self.assertNotIn(b"Invoke-Expression", body)
        self.assertNotIn(b"Set-ExecutionPolicy", body)
        with self.assertRaises(ValueError):
            pack.route_script(HOST, "bad';exit")

    def test_only_named_regular_files_in_the_expected_locations(self):
        info = os.stat_result((stat.S_IFREG, 4, 3, 1, 0, 0, len(DATA), 0, 0, 0))
        for name, folder in [(COUNTER, pack.HERE), (ZIP, pack.run.PROFILES),
                             ("Kino-Portable-Debian.zip", pack.run.PROFILES)]:
            stream = io.BytesIO(DATA)
            stream.fileno = lambda: 5
            with patch.object(pack.run, "check_folder") as check, \
                    patch.object(Path, "lstat", return_value=info), \
                    patch.object(Path, "open", return_value=stream), \
                    patch.object(pack.os, "fstat", return_value=info):
                self.assertEqual(pack.load(name), DATA)
                self.assertEqual([call.args[0] for call in check.call_args_list], [folder, folder / name])

    def test_no_arbitrary_path_or_redirect(self):
        for name in ("", "console.log", "../" + ZIP, "..\\" + ZIP, "C:\\" + COUNTER, ZIP + ":data",
                     "Kino-Portable-Debian-v0.zip", "Kino-Compteur.cmd & echo", ZIP + "\n"):
            with self.assertRaises(ValueError):
                pack.load(name)
        with patch.object(pack.run, "check_folder", side_effect=ValueError), patch.object(Path, "open") as read:
            with self.assertRaises(ValueError):
                pack.load(ZIP)
            read.assert_not_called()

    @patch.object(pack.subprocess, "run")
    @patch.object(pack, "load", return_value=DATA)
    def test_no_network_for_ambiguous_pairs_or_missing_tls_runtime(self, load, launch):
        for guest in (HOST, "192.168.22.255", "192.168.22.0", "127.0.0.1", "192.168.23.1", "a;echo"):
            with self.assertRaises(ValueError):
                pack.offer(HOST, guest, ZIP)
        load.assert_not_called()
        with patch.object(pack.shutil, "which", return_value=None), self.assertRaises(ValueError):
            pack.offer(HOST, GUEST, ZIP)
        launch.assert_not_called()

    @patch.object(pack.subprocess, "run")
    @patch.object(pack.ssl, "SSLContext")
    @patch.object(pack.tempfile, "NamedTemporaryFile")
    @patch.object(pack.run, "check_folder")
    def test_only_encrypted_pkcs8_in_disposable_file_even_on_load_error(self, folder, temporary, tls, run):
        here = Path(__file__).parent.resolve()
        pin = b"A" * 43 + b"="
        pem = b"-----BEGIN ENCRYPTED PRIVATE KEY-----\nfixture"
        run.return_value.stdout = pin + b"\n" + pem
        key = temporary.return_value
        key.name = str(here / "example.pem")
        tls.return_value.load_cert_chain.side_effect = OSError
        with patch.dict(os.environ, ProgramFiles=str(here)), \
                patch.object(pack.shutil, "which", return_value=str(here / "pwsh.exe")), \
                patch.object(Path, "unlink", autospec=True) as unlink:
            with self.assertRaises(OSError):
                pack.identity()
            key.write.assert_called_once_with(pem)
            unlink.assert_called_once_with(Path(key.name), missing_ok=True)
            folder.assert_called_once_with(pack.run.PROFILES)
            self.assertEqual(temporary.call_args.kwargs["dir"], pack.run.PROFILES)
            password = run.call_args.kwargs["input"].decode().strip()
            self.assertNotIn(password, str(run.call_args.args))
            tls.return_value.load_cert_chain.assert_called_once_with(key.name, password=password)
            run.return_value.stdout = pin + b"\n-----BEGIN PRIVATE KEY-----"
            with self.assertRaises(ValueError):
                pack.identity()
            self.assertEqual(temporary.call_count, 1)

    @patch.object(pack, "identity")
    @patch.object(pack, "load", return_value=DATA)
    @patch.object(pack.socket, "socket")
    def test_only_pinned_guest_once_and_no_token_in_command(self, sock, load, identity):
        code = "ab" * 16
        context = MagicMock()
        identity.return_value = context, "MOCK_PIN"
        listener = sock.return_value.__enter__.return_value
        listener.getsockname.return_value = HOST, 12345
        other, guest = MagicMock(), MagicMock()
        listener.accept.side_effect = [(other, ("192.168.22.98", 1)), (guest, (GUEST, 2))]
        stream = context.wrap_socket.return_value.__enter__.return_value
        stream.recv.side_effect = [b"GE", f"T /{code} HTTP/1.1\r\n\r\n".encode()]
        with patch.object(pack.socket, "SO_EXCLUSIVEADDRUSE", 1, create=True), \
                patch.object(pack.secrets, "token_hex", return_value=code), patch("builtins.print") as output:
            pack.offer(HOST, GUEST, ZIP)
        command = output.call_args_list[1].args[0]
        self.assertNotIn(code, command)
        self.assertNotIn(DATA.decode(), command)
        for value in (ZIP, f"https://{HOST}:12345/$k", "--interface " + GUEST,
                      "--noproxy '*'", "--pinnedpubkey 'sha256//MOCK_PIN'", "Read-Host",
                      "--no-clobber", "--remove-on-error", "--config -", hashlib.sha256(DATA).hexdigest().upper()):
            self.assertIn(value, command)
        listener.bind.assert_called_once_with((HOST, 0))
        listener.close.assert_called_once()
        context.wrap_socket.assert_called_once_with(guest, server_side=True)
        stream.sendall.assert_called_once()
        header, body = stream.sendall.call_args.args[0].split(b"\r\n\r\n")
        self.assertIn(b"Cache-Control: no-store", header)
        self.assertEqual(body, DATA)

    def test_incomplete_oversized_expired_wrong_method_or_wrong_code_cannot_download(self):
        for request in (b"", b"GET / HTTP/1.1\r\n\r\n", b"HEAD /a HTTP/1.1\r\n\r\n",
                        b"GET /ab HTTP/1.1\r\n\r\n", b"x" * 4096):
            stream = Mock()
            stream.recv.return_value = request
            with self.assertRaises(ValueError):
                pack.send_one(stream, "a", DATA, pack.time.monotonic() + 1)
            stream.sendall.assert_not_called()
        stream = Mock()
        stream.recv.return_value = b"GET /a HTTP/1.1\r\n\r\n"
        with patch.object(pack.time, "monotonic", side_effect=[119, 120]), self.assertRaises(ValueError):
            pack.send_one(stream, "a", DATA, 120)
        stream.sendall.assert_not_called()
