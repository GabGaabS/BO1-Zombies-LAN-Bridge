"""Lire les journaux BO1 du portable depuis le fixe, sans copie locale."""

import argparse
from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from ..party_events import PATTERNS
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from party_events import PATTERNS


LIMIT = 16 * 1024 * 1024
MAX_FILES = 256

# Read-only Python sent over stdin. The remote shell receives a constant command.
# Read the data from the same inode that was selected, even during an upload.
REMOTE = r"""
import json, os, re, stat, sys
from pathlib import Path

base = Path.home() / "kino-journal-v1"
inbox = base / "inbox"
rows = []
if base.exists() and inbox.exists():
    for path in (base, inbox):
        attrs = path.lstat()
        if not stat.S_ISDIR(attrs.st_mode) or attrs.st_mode & 0o022:
            raise ValueError
    for path in inbox.iterdir():
        match = re.fullmatch(r"(party|portable)-[0-9a-f]{32}\.log", path.name)
        if not match or (legacy and match[1] != "portable"):
            continue
        attrs = path.lstat()
        if not stat.S_ISREG(attrs.st_mode) or attrs.st_nlink != 1 or attrs.st_mode & 0o077:
            continue
        if 1 <= attrs.st_size <= limit:
            rows.append((attrs.st_mtime_ns, path, match[1], attrs))
rows.sort(reverse=True)
rows = rows[:max_files]
metadata = [[ns // 1000000000, kind, attrs.st_size] for ns, _, kind, attrs in rows]
out = sys.stdout.buffer
out.write(json.dumps(metadata).encode("ascii") + b"\n")
if 1 <= index <= len(rows):
    _, path, _, original = rows[index - 1]
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not os.path.samestat(original, os.fstat(stream.fileno())):
            raise ValueError
        out.write(stream.read(limit + 1))
"""


def fetch(index, legacy):
    """Zero selects the listing only. No path or user text is passed to the server."""
    if type(index) is not int or not 0 <= index <= MAX_FILES or type(legacy) is not bool:
        raise ValueError
    config = Path.home() / ".ssh/t5zr_debian.conf"
    ssh = str(Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe") if os.name == "nt" else "ssh"
    options = f"index={index}\nlegacy={legacy}\nlimit={LIMIT}\nmax_files={MAX_FILES}\n"
    reply = subprocess.run(
        [ssh, "-T", "-F", str(config), "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
         "-o", "StrictHostKeyChecking=yes", "t5zr-debian", "python3 -I -B -"],
        input=(options + REMOTE).encode("ascii"), stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, check=True, timeout=45,
    )
    header, separator, data = reply.stdout.partition(b"\n")
    if not separator or len(header) > 32768:
        raise ValueError
    metadata = json.loads(header)
    if not isinstance(metadata, list) or len(metadata) > MAX_FILES:
        raise ValueError
    rows = []
    for entry in metadata:
        if not isinstance(entry, list) or len(entry) != 3:
            raise ValueError
        stamp, kind, size = entry
        if (type(stamp) is not int or kind not in ("party", "portable") or
                type(size) is not int or not 1 <= size <= LIMIT):
            raise ValueError
        utc = datetime.fromtimestamp(stamp, timezone.utc)
        rows.append(f"{utc:%Y-%m-%d %H:%M:%S} UTC   {kind}   {size} octets")
    expected = metadata[index - 1][2] if 1 <= index <= len(rows) else 0
    if len(data) != expected:
        raise ValueError
    return rows, data


def events(data, *, counts=False):
    """Include repeated events in file order. A live upload can end mid-line."""
    for number, line in enumerate(BytesIO(data), 1):
        if not line.endswith(b"\n"):
            break
        line = re.sub(rb"\^[0-9]", b"", line).strip()
        if line == b"logfile opened" or line.startswith(b"logfile opened "):
            yield number, "logfile_opened"
            continue
        if line == b"----- FS_Startup -----":
            yield number, "fs_startup"
            continue
        if line:
            for name, pattern in PATTERNS.items():
                match = pattern.search(line)
                if not match:
                    continue
                if counts and name == "browser_listed":
                    yield number, f"{name}   serveurs={int(match[1])} joueurs={int(match[2])}"
                elif counts and name == "browser_filtered":
                    yield number, f"{name}   filtrés={int(match[1])}"
                else:
                    yield number, name


def latest_search(data):
    """Keep the current search and its latest dialog or local connection call."""
    current = []
    attempt = None
    called = False
    for event in events(data, counts=True):
        name = event[1]
        if name in ("logfile_opened", "fs_startup", "ui_list_opened", "ui_refresh_requested"):
            current = [event] if name.startswith("ui_") else []
            attempt = None
            called = False
            continue
        if not current:
            continue
        # Y can be logged on either side of CL_ConnectParty. Only a new
        # dialog or a repeated native call separates attempts in one search.
        if name == "ui_confirmation_requested" or (name == "connect_party_called" and called):
            if attempt is not None:
                del current[attempt:]
            attempt = len(current)
            called = False
        if name in ("ui_confirm_pressed", "connect_party_called") and attempt is None:
            attempt = len(current)
        if name == "connect_party_called":
            called = True
        current.append(event)
    return current


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy", action="store_true", help="Dernier essai de l'ancien profil portable")
    mode.add_argument("--list", action="store_true", help="Lister les journaux du plus récent au plus ancien")
    mode.add_argument("--latest-search", action="store_true",
                      help="Dernière recherche LAN et dernier dialogue ou appel local associé")
    mode.add_argument("--index", type=int, default=1, help="Rang dans la liste actuelle, à partir de 1")
    args = parser.parse_args(argv)
    if not 1 <= args.index <= MAX_FILES:
        parser.error("Rang hors limites.")
    try:
        rows, data = fetch(0 if args.list else args.index, args.legacy)
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
        print("Lecture impossible. Vérifie la connexion SSH au Debian puis réessaie.", file=sys.stderr)
        return 1
    if not rows:
        print("Aucun journal correspondant sur le Debian.")
        return 0
    if args.list:
        for index, row in enumerate(rows, 1):
            print(f"{index:3}   {row}")
        return 0
    if args.index > len(rows):
        print("Ce rang est absent de la liste actuelle.", file=sys.stderr)
        return 1
    print(rows[args.index - 1])
    found = False
    if args.latest_search and not data.endswith(b"\n"):
        print("Journal en cours d’écriture. Dernière recherche non confirmée.")
        return 0
    called = False
    for number, name in (latest_search(data) if args.latest_search else events(data, counts=True)):
        print(f"{number:7}   {name}")
        found = True
        if name == "connect_party_called":
            called = True
    if not found:
        print("Aucun événement reconnu.")
    elif args.latest_search and called:
        print("Un appel local ne confirme ni l’envoi d’une demande ni son admission.")
    if not data.endswith(b"\n"):
        print("Dernière ligne incomplète ignorée.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
