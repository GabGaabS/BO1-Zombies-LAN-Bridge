"""Report an online PC invitation alongside historical PS5 trials.

The caller supplies counters for UDP 3074 -> 3074 from the same observation
window. AFD itself identifies the source, not the destination. An admission
marker is not an independent observation of the player count on both screens.
"""

from dataclasses import dataclass
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import sys
from threading import Thread
import time

if __package__:
    from . import party_events as events
else:
    import party_events as events


MAX_SECONDS = 120
FIELDS = ("udp", "indicated", "dropped", "reads", "unattributed")
# Historical Windows observations, not live console results. See docs/lan-crossplay.md.
PS5_ISOLATED = (6, 6, 0, 0, 0)


def ps5_references():
    """Keep the original ps5 field for existing readers and name its scope."""
    isolated = dict(zip(FIELDS, PS5_ISOLATED))
    return {
        "ps5": isolated,
        "ps5_profile": "isolated_lan",
        "ps5_history": {
            "date": "2026-12-26", "build": "r5417", "route": "local_relay",
            "isolated_lan": {"players": 1, "windows": isolated.copy()},
            # Only include counters documented for this separate trial.
            "connected": {"players": 2, "windows": {"udp": 7, "reads": 7, "dropped": 0},
                          "host_replies": 7},
        },
    }


@dataclass(frozen=True, repr=False)
class Window:
    path: Path
    position: events.LogStart
    started: float


def begin(path=None):
    """Call after observer readiness and before sending the invitation."""
    if path is None:
        root = os.environ.get("LOCALAPPDATA")
        if not root:
            raise ValueError("unavailable")
        path = Path(root) / "Plutonium/storage/t5/main/console.log"
    started = time.monotonic()
    position = events.begin(path)
    if position is None:
        raise ValueError("unavailable")
    if position.partial_line:
        raise ValueError("partial_start")
    return Window(path, position, started)


def _invitation(data):
    # finish_formation follows the most recent invitation. Here all counters
    # span a single window, so a second invitation or party invalidates it.
    state = "unobserved"
    for raw in events._complete_lines(data):
        line = raw.strip()
        if (line.startswith((b"logfile opened", b"----- FS_Startup -----", b"----- CL_Shutdown",
                             b"Party_StopParty", b"Calling Party_StopParty", b"CL_Disconnect"))
                or events.PATTERNS["host_start"].match(line)
                or events.PATTERNS["session_create_requested"].match(line)):
            return "invalidated"
        if events.PATTERNS["invite_sent"].match(line):
            if state != "unobserved":
                return "ambiguous"
            state = "sent"
        elif events.PATTERNS["host_join_request"].match(line):
            if state != "sent" or not re.match(rb"Request for 1 players\b", line, re.I):
                return "ambiguous"
            state = "requested"
        elif events.PATTERNS["member_rejected"].match(line):
            return "rejected"
        elif events.PATTERNS["member_accepted"].match(line):
            if state != "requested":
                return "ambiguous"
            state = "accepted"
    return state


def compare(invitation, counts=None):
    """Classify the two observations without inferring which socket BO1 read."""
    if counts is None:
        return "missing_counters"
    if (not isinstance(counts, (list, tuple)) or len(counts) != len(FIELDS)
            or any(type(n) is not int or not 0 <= n <= 0xffffffff for n in counts)):
        raise ValueError("invalid_counters")
    if invitation != "accepted":
        return "admission_unconfirmed"
    udp, indicated, dropped, reads, unattributed = counts
    if not any(counts):
        return "no_matching_traffic"
    if not udp or udp != indicated or dropped or reads + unattributed > indicated:
        return "inconclusive_counters"
    if reads:
        return "game_read_observed"
    if unattributed:
        return "other_context_only"
    return "admission_without_observed_read"


def finish(start, counts=None):
    """Freeze the log end before parsing. Never return bytes, paths or identities."""
    end = events.begin(start.path)
    elapsed = time.monotonic() - start.started
    invitation = "unobserved"
    if not 0 <= elapsed <= MAX_SECONDS:
        coverage = "expired"
    elif end is None:
        coverage = "unavailable"
    elif end.partial_line:
        coverage = "partial_end"
    else:
        coverage, data = events._read_window(start.path, start.position, end)
        if coverage == "complete_lines":
            invitation = _invitation(data)
    return {"coverage": coverage, "invitation": invitation, "comparison": compare(invitation, counts),
            "pc": None if counts is None else dict(zip(FIELDS, counts)), **ps5_references()}


def _command():
    # Read a bounded ASCII line from the controller pipe without holding a
    # buffered-stream lock if the controller disappears before STOP.
    command = bytearray()
    while len(command) < 64:
        byte = os.read(sys.stdin.fileno(), 1)
        if not byte:
            return b""
        if byte == b"\n":
            return bytes(command).removesuffix(b"\r")
        command.extend(byte)
    return b""


def main():
    """READY -> START -> ACTIVE -> STOP [udp indicated dropped reads unattributed]."""
    print("READY", flush=True)
    try:
        if _command() != b"START":
            return 2
        start = begin()
        print("ACTIVE", flush=True)
        stops = Queue()
        Thread(target=lambda: stops.put(_command()), daemon=True).start()
        command = stops.get(timeout=MAX_SECONDS)
        if command != b"STOP" and not re.fullmatch(rb"STOP(?: [0-9]{1,10}){5}", command):
            return 2
        counts = tuple(map(int, command.split()[1:])) or None
        result = finish(start, counts)
    except Empty:
        print('{"coverage":"expired"}')
        return 2
    except (OSError, ValueError):
        print('{"coverage":"unavailable"}')
        return 2
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
