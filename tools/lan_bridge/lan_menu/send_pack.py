"""Offer one Kino file for two minutes to one Windows laptop. No installation."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import ssl
import stat
import subprocess
import tempfile
import time

if __package__:
    from . import run, select_host
else:
    import run
    import select_host


HERE = Path(__file__).resolve().parent
LIMIT = 1024 * 1024
TTL = 120


def _read_file(path):
    run.check_folder(path.parent)
    run.check_folder(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= LIMIT:
        raise ValueError("Fichier de test invalide.")
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("Fichier remplacé.")
        data = stream.read(LIMIT + 1)
    if len(data) != info.st_size:
        raise ValueError("Taille du fichier modifiée.")
    return data


def load(name):
    if name == "Kino-Compteur.cmd":
        return _read_file(HERE / name)
    if re.fullmatch(r"Kino-Portable-Debian(?:-v[1-9][0-9]?)?\.zip", name):
        return _read_file(run.PROFILES / name)
    raise ValueError("Choisis Kino-Compteur.cmd, Kino-Trajet.ps1 ou un ZIP Kino-Portable-Debian.")


def route_script(address, guest):
    address, guest = select_host.lan_pair(address, guest)
    template = _read_file(HERE / "Kino-Trajet.ps1")
    parser = _read_file(HERE / "routes.ps1")
    for token, value in ((b"__GUEST__", guest.encode("ascii")), (b"__DESKTOP__", address.encode("ascii")),
                         (b"# __ROUTES_FUNCTION__", parser)):
        if template.count(token) != 1:
            raise ValueError("Modèle de mesure incomplet.")
        template = template.replace(token, value)
    return b"\r\n".join(template.splitlines()) + b"\r\n"


def receiver(address, guest, name, pin, digest):
    # curl authenticates our self-signed certificate by the exact SPKI pin.
    # Neither the URL nor its token goes into curl's command line or history.
    return (
        f"$KinoFichier=$null; $f='{name}'; if(Test-Path -LiteralPath $f){{throw 'Fichier deja present'}}; "
        "$k=(Read-Host 'Code du fixe').Replace(' ','').ToLowerInvariant(); "
        "if($k -cnotmatch '\\A[0-9a-f]{32}\\z'){throw 'Code invalide'}; "
        f'"url=https://{address}/$k" | & "$env:SystemRoot\\System32\\curl.exe" '
        f"-q -kfsS --noproxy '*' --proto '=https' --interface {guest} --http1.1 "
        f"--pinnedpubkey 'sha256//{pin}' --max-time 10 --remove-on-error --no-clobber "
        "--output $f --config -; $k=$null; if($LASTEXITCODE){throw 'Echec du transfert'}; "
        "$h=Get-FileHash -LiteralPath $f -Algorithm SHA256 -ErrorAction Stop; "
        f"if($h.Hash -ne '{digest}'){{throw 'SHA256 incorrect, ne pas ouvrir'}}; "
        "$KinoFichier=$h.Path; 'Fichier verifie    '+$KinoFichier"
    )


# .NET issues the ephemeral certificate without using the Windows certificate
# store. Python's OpenSSL serves it because Schannel cannot use ephemeral keys.
CERTIFICATE = r"""
$ErrorActionPreference='Stop'
$rsa=[Security.Cryptography.RSA]::Create(2048)
$req=[Security.Cryptography.X509Certificates.CertificateRequest]::new(
    'CN=Kino', $rsa, [Security.Cryptography.HashAlgorithmName]::SHA256,
    [Security.Cryptography.RSASignaturePadding]::Pkcs1)
$oids=[Security.Cryptography.OidCollection]::new()
[void]$oids.Add([Security.Cryptography.Oid]::new("1.3.6.1.5.5.7.3.1"))
$req.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]::new($oids,$false))
$now=[DateTimeOffset]::UtcNow
$cert=$req.CreateSelfSigned($now.AddMinutes(-1),$now.AddMinutes(3))
$pin=[Convert]::ToBase64String([Security.Cryptography.SHA256]::HashData($rsa.ExportSubjectPublicKeyInfo()))
$pbe=[Security.Cryptography.PbeParameters]::new('Aes256Cbc','SHA256',200000)
$key=$rsa.ExportEncryptedPkcs8PrivateKeyPem([Console]::ReadLine(),$pbe)
[Console]::WriteLine($pin)
[Console]::WriteLine($cert.ExportCertificatePem())
[Console]::WriteLine($key)
"""


def identity():
    exe = shutil.which("pwsh.exe")
    if not exe or not Path(exe).resolve().is_relative_to(Path(os.environ["ProgramFiles"]).resolve()):
        raise ValueError("PowerShell 7 est nécessaire sur le fixe.")
    password = secrets.token_hex(32)
    result = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", CERTIFICATE],
                            input=(password + "\n").encode("ascii"), capture_output=True,
                            timeout=10, check=True)
    pin, _, pem = result.stdout.partition(b"\n")
    if not re.fullmatch(rb"[A-Za-z0-9+/]{43}=", pin.strip()) or b"BEGIN ENCRYPTED PRIVATE KEY" not in pem:
        raise ValueError("Certificat temporaire invalide.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    run.check_folder(run.PROFILES)
    # OpenSSL requires a filename. Only encrypted PKCS#8 ever reaches disk.
    key = tempfile.NamedTemporaryFile(dir=run.PROFILES, prefix=".kino-", suffix=".pem", delete=False)
    try:
        with key:
            key.write(pem)
        context.load_cert_chain(key.name, password=password)
    finally:
        Path(key.name).unlink(missing_ok=True)
    return context, pin.strip().decode("ascii")


def send_one(stream, code, data, deadline):
    header = bytearray()
    while b"\r\n\r\n" not in header:
        left = deadline - time.monotonic()
        if left <= 0 or len(header) >= 4096:
            raise ValueError("Requête expirée ou trop longue.")
        stream.settimeout(min(left, 4))
        chunk = stream.recv(4096 - len(header))
        if not chunk:
            raise ValueError("Requête incomplète.")
        header.extend(chunk)
    if time.monotonic() >= deadline or not header.startswith(f"GET /{code} HTTP/1.1\r\n".encode("ascii")):
        raise ValueError("Lien incorrect ou expiré.")
    stream.sendall(b"HTTP/1.1 200 OK\r\nCache-Control: no-store\r\nConnection: close\r\n"
                   b"Content-Type: application/octet-stream\r\nContent-Length: "
                   + str(len(data)).encode() + b"\r\n\r\n" + data)


def offer(address, guest, name):
    address, guest = select_host.lan_pair(address, guest)
    data = route_script(address, guest) if name == "Kino-Trajet.ps1" else load(name)
    context, pin = identity()
    digest = hashlib.sha256(data).hexdigest().upper()
    code = secrets.token_hex(16)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((address, 0))
        listener.listen(1)
        endpoint = f"{address}:{listener.getsockname()[1]}"
        print("Portable    Copie cette commande dans PowerShell depuis un dossier vide.")
        print(receiver(endpoint, guest, name, pin, digest))
        print("Code temporaire    " + " ".join(code[i:i+8] for i in range(0, 32, 8)))
        print("SHA256             " + digest, flush=True)
        deadline = time.monotonic() + TTL
        while (left := deadline - time.monotonic()) > 0:
            listener.settimeout(left)
            conn, peer = listener.accept()
            with conn:
                if peer[0] != guest:
                    continue
                listener.close()
                conn.settimeout(min(left, 5))
                with context.wrap_socket(conn, server_side=True) as tls:
                    send_one(tls, code, data, deadline)
                return
        raise TimeoutError


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixe")
    parser.add_argument("portable")
    parser.add_argument("fichier")
    args = parser.parse_args()
    try:
        offer(args.fixe, args.portable, args.fichier)
    except (OSError, KeyError, subprocess.SubprocessError, ValueError):
        parser.exit(1, "Envoi interrompu. Vérifie le fichier, le LAN et PowerShell 7 sur le fixe.\n")
    print("Envoi terminé. Compare les deux empreintes SHA256 avant d’ouvrir le fichier.")
