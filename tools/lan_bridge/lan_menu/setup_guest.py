"""Install the private log receiver or manage its single upload-only SSH key."""

import argparse
import base64
import ipaddress
import os
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
CONFIG = Path.home() / ".ssh/t5zr_debian.conf"
OPENSSH = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/OpenSSH"
SSH = [str(OPENSSH / "ssh.exe"), "-T", "-F", str(CONFIG), "-o", "BatchMode=yes", "-o", "ConnectTimeout=6"]
ALIAS = "t5zr-debian"


def key_blob(line):
    match = re.fullmatch(r"ssh-ed25519 ([a-zA-Z0-9+/]{68}) kino-log-upload", line.strip())
    if not match or not base64.b64decode(match[1], validate=True).startswith(
            b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"):
        raise ValueError("Clé publique dédiée incorrecte.")
    return match[1]


def destination():
    settings = subprocess.check_output(SSH + ["-G", ALIAS], text=True)
    options = dict(line.split(" ", 1) for line in settings.splitlines() if " " in line)
    address = ipaddress.IPv4Address(options["hostname"])
    if (not address.is_private or address.is_loopback or options["port"] != "22"
            or options["user"] != "t5zr" or options["stricthostkeychecking"] not in ("true", "yes")):
        raise ValueError("Profil SSH inattendu.")
    return str(address), options["userknownhostsfile"]


def private_sync():
    address, known_hosts = destination()
    pinned = subprocess.check_output([str(OPENSSH / "ssh-keygen.exe"), "-F", address, "-f", known_hosts],
                                     text=True)
    keys = [line.split()[2] for line in pinned.splitlines()
            if len(line.split()) >= 3 and line.split()[1] == "ssh-ed25519"]
    if len(keys) != 1:
        raise ValueError("Impossible de confirmer la clé du serveur.")
    blob = key_blob("ssh-ed25519 " + keys[0] + " kino-log-upload")
    template = (HERE / "sync.cmd").read_text(encoding="ascii")
    return template.replace("__ADDRESS__", address).replace(
        "__HOST_KEY__", "ssh-ed25519 " + blob).replace("\n", "\r\n").encode("ascii")


def pack(path):
    if __package__:
        from . import build, run, portable
    else:
        import build, run, portable
    portable.build_pack(path, build.build(party=True), *run.profile_files(party=True), sync=private_sync())


def remote(program):
    result = subprocess.run(SSH + [ALIAS, "python3 -I -B -"], input=program.encode(), timeout=45)
    if result.returncode:
        raise ValueError("Échec de la vérification ou de l'installation sur Debian.")


# The only remote command string is fixed. Inputs are passed as data on stdin.
INSTALL = r'''
import datetime, fcntl, hashlib, os, re, secrets, stat
from pathlib import Path
os.umask(0o077)
home = Path.home()
folder = home / "kino-journal-v1"
ssh = home / ".ssh"
auth = ssh / "authorized_keys"
def check(path, mode):
    st = path.lstat()
    if st.st_uid != os.getuid() or st.st_mode != mode or (path.is_file() and st.st_nlink != 1):
        raise ValueError("permissions")

def save(path, data):
    tmp = path.with_name(".kino-" + secrets.token_hex(16))
    with tmp.open("xb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)

if str(home) != "/home/t5zr":
    raise ValueError("account")
check(ssh, stat.S_IFDIR | 0o700)
lock = os.open(ssh, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
fcntl.flock(lock, fcntl.LOCK_EX)
check(auth, stat.S_IFREG | 0o600)
if action == "install":
    folder.mkdir(mode=0o700, exist_ok=True)
check(folder, stat.S_IFDIR | 0o700)
if trial:
    folder = folder / "verification"
    if action == "install":
        folder.mkdir(mode=0o700, exist_ok=True)
    check(folder, stat.S_IFDIR | 0o700)
script = folder / "receive_log.py"
inbox = folder / "inbox"
if action == "install":
    inbox.mkdir(mode=0o700, exist_ok=True)
    check(inbox, stat.S_IFDIR | 0o700)
    if os.path.lexists(script):
        check(script, stat.S_IFREG | 0o600)
        if script.read_bytes() != source:
            raise ValueError("receiver differs")
    else:
        save(script, source)
    check(script, stat.S_IFREG | 0o600)
    print("Receiver ready", hashlib.sha256(script.read_bytes()).hexdigest()[:12])
    raise SystemExit

tag = b" kino-uploader-v1" + (b"-check" if trial else b"")
old = auth.read_bytes()
lines = old.splitlines(keepends=True)
matches = [line for line in lines if line.rstrip().endswith(tag)]
prefix = 'restrict,from="' + network + '",'
command = 'command="/usr/bin/python3 -I -B ' + str(script) + '" ssh-ed25519 '
expiry = rb'expiry-time="\d{14}Z",' if trial else b''
allowed = re.escape(prefix.encode()) + expiry + re.escape(command.encode()) + rb'AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}' + tag
if len(matches) > 1 or any(not re.fullmatch(allowed, line.rstrip()) for line in matches):
    raise ValueError("unexpected entry")
if action == "revoke":
    if matches:
        if auth.read_bytes() != old:
            raise ValueError("concurrent update")
        save(auth, b"".join(line for line in lines if line not in matches))
    print("Upload key absent")
    raise SystemExit
check(script, stat.S_IFREG | 0o600)
if script.read_bytes() != source:
    raise ValueError("unexpected receiver")
if trial:
    expiration = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=20)
    prefix += 'expiry-time="' + expiration.strftime('%Y%m%d%H%M%SZ') + '",'
entry = (prefix + command + key).encode() + tag + b"\n"
if matches:
    if matches[0] != entry:
        raise ValueError("a different key is already registered")
elif key.encode() in old:
    raise ValueError("key already used")
else:
    if auth.read_bytes() != old:
        raise ValueError("concurrent update")
    save(auth, old + (b"" if old.endswith(b"\n") else b"\n") + entry)
print("Upload-only key ready")
'''


def configure(action, *, line="", trial=False):
    key = key_blob(line) if action == "authorize" else ""
    host, _ = destination()
    network = str(ipaddress.IPv4Network(host + "/24", strict=False))
    source = (HERE / "receive_log.py").read_bytes()
    compile(source, "receive_log.py", "exec")
    if action not in ("install", "authorize", "revoke"):
        raise ValueError("Action inconnue.")
    inputs = (action, trial, key, network, source)
    remote("action, trial, key, network, source = " + repr(inputs) + "\n" + INSTALL)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "authorize", "revoke", "pack"])
    options = parser.parse_args()
    try:
        if options.action == "pack":
            pack(HERE.parents[2] / ".lan-bridge-local/Kino-Portable-Debian.zip")
        else:
            line = input("Ligne publique ssh-ed25519 du portable > ") if options.action == "authorize" else ""
            configure(options.action, line=line)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit("Vérifie le profil SSH et la clé publique du portable.") from error
