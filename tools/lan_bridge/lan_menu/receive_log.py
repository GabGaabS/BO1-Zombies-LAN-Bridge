"""Single-purpose forced SSH command for the Debian test account."""

import hashlib
import os
from pathlib import Path
import re
import secrets
import signal
import stat
import sys


INBOX = Path(__file__).resolve().parent / "inbox"
MAX_LOG = 16 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
MAX_FILES = 256
COMMAND = re.compile(r"kino-v1 (party|portable) ([0-9a-f]{32}) ([1-9][0-9]{0,7}) ([0-9a-f]{64})")


def parse(command):
    match = COMMAND.fullmatch(command)
    if not match or int(match[3]) > MAX_LOG:
        raise ValueError
    return f"{match[1]}-{match[2]}.log", int(match[3]), match[4]


def payload(stream, size, digest):
    data = stream.read(size)
    if len(data) != size or stream.read(1) or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError
    return data


def publish(folder, name, data):
    """Caller holds the directory lock. Count all regular files against the quota."""
    count, total = 1, len(data)
    previous = None
    with os.scandir(folder) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError
            if entry.name == name:
                previous = info
            else:
                count += 1
                total += info.st_size
            if count > MAX_FILES or total > MAX_TOTAL:
                raise ValueError

    if previous is not None:
        if previous.st_size > len(data):
            raise ValueError
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
        with os.fdopen(fd, "rb") as old:
            if not os.path.samestat(previous, os.fstat(fd)) or not data.startswith(old.read()):
                raise ValueError
        if previous.st_size == len(data):
            return

    temp = ".incoming-" + secrets.token_hex(16)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(data)
            target.flush()
            os.fsync(fd)
        os.replace(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
        os.fsync(folder)
    except BaseException:
        try:
            os.unlink(temp, dir_fd=folder)
        except FileNotFoundError:
            pass
        raise


def receive(command, stream):
    import fcntl

    name, size, digest = parse(command)
    INBOX.mkdir(mode=0o700, exist_ok=True)
    folder = os.open(INBOX, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(folder)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError
        # Serialize input as well as publication to bound memory across uploads.
        fcntl.flock(folder, fcntl.LOCK_EX)
        publish(folder, name, payload(stream, size, digest))
    finally:
        os.close(folder)
    return digest


def timeout(*_args):
    raise TimeoutError


def main():
    os.umask(0o077)
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(45)
    try:
        digest = receive(os.environ.get("SSH_ORIGINAL_COMMAND", ""), sys.stdin.buffer)
    except (OSError, ValueError):
        print("REFUSED")
        return 1
    finally:
        signal.alarm(0)
    print("OK", digest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
