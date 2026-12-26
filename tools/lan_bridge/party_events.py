"""Classify known BO1 lobby diagnostics in the part of the log written during one test."""

from dataclasses import dataclass
import os
from pathlib import Path
import re


LIMIT = 128 * 1024
# Separate the console's answer from the startup dump (shortversion "r...").
VERSION_QUERY = re.compile(rb'"shortversion"\s+is:\s*"r?\d+"\s+default:', re.I)
MODE_DVARS = (b"systemlink", b"onlinegame", b"party_host", b"systemlinkparty",
              b"systemlinkpartyandhost", b"xblive_privatematch", b"com_useRawUDP")
MODE_VALUE = re.compile(rb'"(\w+)"\s+is:\s*"([01])"\s+default:\s*"[01]"')
MARKERS = {
    "host_start": (b"Calling PartyHost_StartParty",),
    "session_create_requested": (b"Calling dwCreateSession",),
    "session_status_unavailable": (b"Failed to retrieve session create status",),
    "qos_listen_requested": (b"calling XNetQosListen( ENABLE ) for session",),
    "session_modified": (b"Session modify complete",),
    "getinfo_not_host": (b"Ignoring getInfo message because we are not the party host",),
    "wrong_netcode": (b"partyJoinFailedWrongNetcode", b"Incompatible party net code",
                      b"rejected connect from protocol version"),
    "already_running": (b"partyJoinFailedGameRunning", b"EXE_ERR_CANNOTJOININPROGRESS",
                        b"Impossible de rejoindre une partie en cours",
                        b"join in progress is disabled", b"join in progress isn't allowed in COOP"),
    "inactive_party": (b"party is inactive", b"not in a party/lobby"),
    "ranked_or_full": (b"match is ranked or full",),
    "join_received": (b"Received joinParty",),
    "direct_received": (b"Received connectReq",),
    "direct_reply": (b"Received connectRes",),
    "mod_info_requested": (b"Received mod dl info! Sending response",),
    "mod_info_received": (b"Received mod dl info response",),
    "mod_mismatch": (b"fs_game mismatch",),
    "session_id_unregistered": (b"Security ID is not registered",),
    "session_id_rejected": (b"Received a packet with invalid security ID",),
    "session_reset_received": (b"Received bad_security_id error reset",),
    "session_id_missing": (b"secID not in keymap",),
    "session_established": (b"DTLS established",),
    "server_redirect": (b"Telling them to join",),
    "session_error": (b"EXE_ERROR_JOINING_SESSION", b"XBOXLIVE_CANTJOINSESSION", b"BD_INVALID_SESSION_ID",
                      b"BD_INVALID_SESSION_NONCE"),
    "join_refused": (b"Received partyJoinFailed",),
    "no_public_slot": (b"Rejecting incoming party member because the party has no open public slots",
                       b"Not enough public slots for another public player"),
    "party_full": (b"Rejecting incoming party member because the party is full",),
    "member_rejected": (b"Rejecting incoming party member",),
    "member_accepted": (b"Accepting incoming party member",),
    "joined_lobby": (b"Successfully joined lobby", b"Successfully joined party"),
    "invite_accepted": (b"Acceptinvite async successful, joining session",),
    "session_lookup": (b"GetSessionByID successful, joining session",),
    "address_pending": (b"Registered new address handle (not resolved) in slot",),
    "secure_socket_wait": (b"dwCheckConnections() Secure socket timing out in 5 seconds",),
    "secure_socket_timeout": (b"dwCheckConnections() Secure socket timed out",),
    "host_unreachable": (b"EXE_HOSTUNREACH",),
    "address_error": (b"Unable to register party host's address", b"Error converting net address",
                      b"No address handles found matching the real address",
                      b"Unable to get xnaddr from connecting player"),
    "join_attempt": (b"Calling PartyClient_JoinParty",),
}
PATTERNS = {name: re.compile(rb"\b(?:" + b"|".join(map(re.escape, phrases)) + rb")\b", re.I)
            for name, phrases in MARKERS.items()}
# Both private and LAN clients have printed this line with zero before updating
# their sessions. It is not the remote admission result.
PATTERNS["session_create_zero"] = re.compile(rb"\bSESSION CREATE ERROR 0\s*$", re.I)
PATTERNS["session_create_nonzero"] = re.compile(rb"\bSESSION CREATE ERROR -?[1-9]\d{0,9}\s*$", re.I)
# party_debug prints this after command dispatch, before the host's reply checks.
PATTERNS["lan_party_query"] = re.compile(
    rb"^oob: 2getinfo from (?:[0-9]{1,3}\.){3}[0-9]{1,3}\s*$", re.I)
PATTERNS["invite_sent"] = re.compile(rb"^\s*Invite success\s*$", re.I)
PATTERNS["invite_received"] = re.compile(rb"^\s*Received invite from\s+\S", re.I)
# This line precedes construction of joinParty. It cannot confirm transmission.
PATTERNS["room_query_prepared"] = re.compile(
    rb"^\s*Asking if another party has room for [1-4] players\s*$", re.I)
PATTERNS["party_reply_timeout"] = re.compile(
    rb"^\s*connect timeout after -?[0-9]{1,10}ms \(realtime is -?[0-9]{1,10}\)\s*$", re.I)
PATTERNS["host_join_request"] = re.compile(rb"^\s*Request for [1-4] players to join the\b", re.I)
PATTERNS["member_join_received"] = re.compile(
    rb"^\s*(?:Received memberJoin but we are not the host\.\s+Telling them it failed"
    rb"|Got stray memberJoin message|Got duplicate memberJoin message from client)\b", re.I)
PATTERNS["connect_party_called"] = re.compile(
    rb"^\s*CL_ConnectParty\(\) was called, calling Party_StopParty\s*$", re.I)
PATTERNS["potential_host_set"] = re.compile(rb"^\s*Setting potentialHost\.addr to (?!%s)\S+\s*$", re.I)
PATTERNS["lan_config"] = re.compile(rb"^\s*execing default_systemlink\.cfg from fastfile\s*$", re.I)
PATTERNS["online_config"] = re.compile(rb"^\s*execing default_xboxlive_sp\.cfg from fastfile\s*$", re.I)
# Console echo, actual UI script and browser result can occur independently.
PATTERNS["ui_refresh_extra_input"] = re.compile(
    rb"^\s*\][\\/]?openmenu\s+t5zr_refresh\S{1,32}\s*$", re.I)
PATTERNS["browser_listed"] = re.compile(
    rb"^\s*([0-9]{1,5}) servers listed in browser with ([0-9]{1,6}) players\.\s*$", re.I)
PATTERNS["browser_filtered"] = re.compile(
    rb"^\s*([0-9]{1,5}) servers not listed \(filtered out by game browser settings\)\.?\s*$", re.I)
PATTERNS["browser_ping"] = re.compile(
    rb"^\s*ping time [0-9]{1,6}ms from (?:[0-9]{1,3}\.){3}[0-9]{1,3}:[0-9]{1,5}\s*$", re.I)
PATTERNS["empty_endpoint_reported"] = re.compile(
    rb"^\s*Unable to connect to 0\.255\.0\.255:0, aborting\s*$", re.I)
# This is the address formatted on failure, not a packet destination.
PATTERNS["loopback_endpoint_reported"] = re.compile(
    rb"^Unable to connect to 127\.0\.0\.1:[0-9]{1,5}, aborting$", re.I)
PATTERNS["send_network_unreachable"] = re.compile(
    rb"^(?:Error: )?Sys_SendPacket: WSAENETUNREACH$", re.I)
# The list can fire a selection callback even when it contains no servers.
for marker, script in {
    "ui_list_opened": b"zrlist",
    "ui_refresh_requested": b"zrscan",
    "ui_selection_changed": b"zrrow",
    "ui_confirmation_requested": b"zrselect",
    "ui_confirm_pressed": b"zrjoin",
}.items():
    PATTERNS[marker] = re.compile(rb"^\s*execing " + script + rb"\.cfg from disk\s*$", re.I)

FRONTEND_NAMES = (b"systemlink", b"splitscreen", b"onlinegame")
FRONTEND_REPLIES = tuple(b'"' + name + b'"' for name in FRONTEND_NAMES)
FRONTEND_MODES = {b"100": "systemlink", b"001": "online", b"101": "mixed"}
SPLIT_UNKNOWN = re.compile(rb'Unknown command:?\s+"splitscreen"', re.I)
FRONTEND_END = re.compile(VERSION_QUERY.pattern + rb'\s*"r?\d+"', re.I)


def frontend_mode(lines):
    """Match one ordered menu readback. This says nothing about network admission."""
    values = []
    result = None
    scripted = False
    for raw in lines:
        line = raw.strip()
        if (line.startswith((b"logfile opened", b"----- FS_Startup -----", b"Party_StopParty",
                             b"CL_Live_StartPartyHost()", b"Calling Party_StopParty()", b"]systemlink",
                             b"execing zrfront.cfg"))
                or PATTERNS["host_start"].match(line)):
            values = []
            result = None
            scripted = line == b"execing zrfront.cfg from disk"
        if line.startswith(b'"systemlink"'):
            if values:
                scripted = False
            values = []
            result = None
        if VERSION_QUERY.match(line) and values:
            if FRONTEND_END.fullmatch(line) and len(values) == len(FRONTEND_NAMES):
                if values[1] == b"?":
                    result = {b"10": "lan_split_unknown", b"01": "online_split_unknown",
                              b"11": "mixed_split_unknown", b"00": "idle_split_unknown"}[values[0] + values[2]]
                else:
                    result = FRONTEND_MODES.get(b"".join(values), "other")
            values = []
            scripted = False
        elif SPLIT_UNKNOWN.fullmatch(line):
            values = values + [b"?"] if len(values) == 1 else []
            result = None
        elif line.startswith(FRONTEND_REPLIES):
            reply = MODE_VALUE.fullmatch(line)
            # r5369 displays the unknown splitscreen command on screen only.
            if scripted and len(values) == 1 and reply and reply[1] == b"onlinegame":
                values.append(b"?")
            if reply and len(values) < len(FRONTEND_NAMES) and reply[1] == FRONTEND_NAMES[len(values)]:
                values.append(reply[2])
            else:
                values = []
                result = None
                scripted = False
    return result


def lan_profile_log(profile: str):
    if not re.fullmatch(r"kino_lan_[a-z0-9_]{1,48}", profile):
        raise ValueError("Invalid LAN profile")
    root = Path(__file__).resolve().parents[2] / ".lan-bridge-local"
    folder = "mods/t5zr_link" if profile.startswith("kino_lan_menu_") else "main"
    if profile.startswith("kino_lan_scan_"):
        folder = "mods/t5zr_scan"
    if profile.startswith("kino_lan_party_"):
        folder = "mods/t5zr_party"
    log = root / profile / folder / "console.log"
    if log.resolve() != log:
        raise ValueError("Redirected LAN profile")
    return log


@dataclass(frozen=True)
class LogStart:
    identity: tuple
    offset: int
    partial_line: bool


def last_mode_check(data: bytes):
    """Classify the last zrcheck.cfg readback in one test window, independent of admission."""
    if b"zrcheck.cfg" not in data:
        return None
    lines = re.sub(rb"\^[0-9]", b"", data).split(b"\n")
    for index in reversed(range(len(lines))):
        header = lines[index].strip()
        if header == b"execing zrcheck.cfg from disk":
            break
        if (header.startswith((b"]exec zrcheck.cfg", b"execing zrcheck.cfg",
                               b"----- FS_Startup -----", b"logfile opened"))
                or b"Party_StopParty" in header or PATTERNS["host_start"].search(header)):
            return None
    else:
        return None

    replies = iter(lines[index + 1:-1])
    values = []
    for name in MODE_DVARS:
        line = next(replies, b"").strip()
        if values and line == b"Domain is 0 or 1":
            line = next(replies, b"").strip()
        match = MODE_VALUE.fullmatch(line)
        if not match or match[1] != name:
            return None
        values.append(match[2] == b"1")

    lan, online, host, lan_party, lan_host, private, raw_udp = values
    if lan and online and host and lan_party and lan_host:
        mode = "systemlink_private_host" if private else "systemlink_online_host"
    elif lan and not online:
        mode = "systemlink_host" if host and lan_party and lan_host else "systemlink_selected"
    elif online and host and private and not (lan or lan_party or lan_host):
        mode = "private_host"
    else:
        mode = "other"
    return {"mode": mode, "raw_udp": raw_udp}


def begin(path: Path):
    try:
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            stream.seek(max(0, stat.st_size - 1))
            return LogStart((stat.st_dev, stat.st_ino), stat.st_size,
                            bool(stat.st_size and stream.read(1) != b"\n"))
    except OSError:
        return None


def _read_window(path: Path, start, end=None):
    if start is None:
        return "unavailable", None
    try:
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            if end is not None and (end.identity != start.identity or end.offset > stat.st_size):
                return "log_changed", None
            added = (end.offset if end is not None else stat.st_size) - start.offset
            if (stat.st_dev, stat.st_ino) != start.identity or added < 0:
                return "log_changed", None
            if added == 0:
                return "no_writes", None
            if added > LIMIT:
                return "over_limit", None
            stream.seek(start.offset)
            data = stream.read(added)
    except OSError:
        return "unavailable", None
    if len(data) != added:
        return "log_changed", None
    if start.partial_line:
        data = data.partition(b"\n")[2]
    return ("complete_lines" if b"\n" in data else "no_complete_lines"), data


def _complete_lines(data):
    return re.sub(rb"\^[0-9]", b"", data).split(b"\n")[:-1]


PORT_REPLY = re.compile(rb'"net_broadcast_port"\s+is:\s*"([^"]*)"\s+default:\s*"([^"]*)"', re.I)
PORT_UNKNOWN = re.compile(rb'''Unknown command:?\s+["']?net_broadcast_port["']?\.?''', re.I)
INTEGER_DOMAIN = re.compile(rb"Domain is any integer(?: from -?\d+ to -?\d+| -?\d+ or (?:bigger|smaller))?", re.I)


def broadcast_readback(path: Path, start):
    """Only trust a named reply between new net_port and shortversion readbacks."""
    coverage, data = _read_window(path, start)
    result = {"coverage": coverage, "status": "incomplete"}
    if not data:
        return result
    block = None
    for raw in _complete_lines(data):
        line = raw.strip()
        if line.startswith((b"logfile opened", b"----- FS_Startup -----", b"]net_port")):
            block = None
        elif re.fullmatch(rb'"net_port"\s+is:\s*"28960"\s+default:\s*"\d{1,5}"', line, re.I):
            block = []
        elif block is not None:
            if VERSION_QUERY.match(line):
                break
            block.append(line)
    else:
        return result
    replies = [(i, s) for i, s in enumerate(block)
               if PORT_UNKNOWN.fullmatch(s) or s.lower().startswith(b'"net_broadcast_port"')]
    if not replies:
        return dict(result, status="no_named_reply")
    if len(replies) != 1:
        return dict(result, status="ambiguous")
    index, line = replies[0]
    if PORT_UNKNOWN.fullmatch(line):
        return dict(result, status="unknown_command")
    value = PORT_REPLY.fullmatch(line)
    if not value:
        return dict(result, status="unparsed")
    domain = block[index + 1] if index + 1 < len(block) else b""
    if domain.lower() == b"domain is any text":
        return dict(result, status="text_domain")
    if not INTEGER_DOMAIN.fullmatch(domain):
        return dict(result, status="unconfirmed_domain")
    if not all(re.fullmatch(rb"[0-9]{1,5}", v) and int(v) <= 65535 for v in value.groups()):
        return dict(result, status="invalid_port")
    return dict(result, status="integer_domain", port=int(value[1]), default=int(value[2]))


SEARCH_UNKNOWN = re.compile(rb'''Unknown command:?\s+["']?localservers["']?\.?''', re.I)
SOURCE_REPLY = re.compile(rb'"ui_netSource"\s+is:\s*"([0-5])"\s+default:\s*"[0-5]"', re.I)


def finish_pc_search(path: Path, start):
    """Keep local console evidence separate from the Debian broadcast counts."""
    coverage, data = _read_window(path, start)
    result = {"coverage": coverage, "command": "incomplete", "source": "unconfirmed"}
    echoes = errors = 0
    sources = []
    for raw in _complete_lines(data or b""):
        line = raw.strip()
        if line.startswith((b"logfile opened", b"----- FS_Startup -----")):
            return result
        if line.lower() == b"]localservers":
            echoes += 1
        elif SEARCH_UNKNOWN.fullmatch(line):
            errors += 1
        elif VERSION_QUERY.match(line) and (echoes or errors):
            if echoes > 1 or errors > 1:
                result["command"] = "ambiguous"
            else:
                result["command"] = "unknown_command" if errors else "echo_only"
                if len(sources) == 1:
                    result["source"] = "zero" if sources[0] == b"0" else "nonzero"
            return result
        elif not (echoes or errors):
            source = SOURCE_REPLY.fullmatch(line)
            if source:
                sources.append(source[1])
    return result


def finish_formation(path: Path, start):
    """Track one host's newest invitation sequence without attributing it to a player."""
    coverage, data = _read_window(path, start)
    invitation = "unobserved"
    started = modified = False
    lines = _complete_lines(data or b"")
    for raw in lines:
        line = raw.strip()
        if line.startswith((b"----- FS_Startup -----", b"logfile opened", b"Party_StopParty")):
            invitation = "unobserved"
            started = modified = False
        elif PATTERNS["host_start"].match(line):
            invitation = "unobserved"
            started, modified = True, False
        elif PATTERNS["session_create_requested"].match(line):
            invitation = "unobserved"
            modified = False
        elif PATTERNS["session_modified"].match(line):
            modified = True
        elif PATTERNS["invite_sent"].match(line):
            invitation = "sent"
        elif PATTERNS["host_join_request"].match(line):
            if invitation == "sent" and re.match(rb"Request for 1 players\b", line, re.I):
                invitation = "requested"
            else:
                invitation = "unobserved"
        elif PATTERNS["member_rejected"].match(line):
            invitation = "unobserved"
        elif PATTERNS["member_accepted"].match(line):
            invitation = "accepted" if invitation == "requested" else "unobserved"
    result = {"coverage": coverage, "invitation": invitation,
              "host_started": started, "session_modified": modified}
    mode = frontend_mode(lines)
    if mode is not None:
        result["frontend_mode"] = mode
    return result


def _markers(lines, *, exclude=None):
    return [key for key, pattern in PATTERNS.items()
            if key != exclude and any(pattern.search(line) for line in lines)]


def finish_console_trial(path: Path, start, host_checks_ok):
    """Keep control traffic separate from any evidence of a session request."""
    coverage, data = _read_window(path, start)
    lines = _complete_lines(data) if data else []
    # The relay issues connectReq itself. Delayed writes and other senders make
    # subtraction unreliable even if the two counts happen to match.
    direct = PATTERNS["direct_received"]
    count = sum(1 for line in lines if direct.search(line)) if lines else None
    return {"coverage": coverage, "host_checks_ok": host_checks_ok,
            "unattributed_connect_req_lines": count,
            "markers": _markers(lines, exclude="direct_received")}


def finish(path: Path, start, *, end=None):
    """Return labels only. Output cannot identify which player triggered a log line."""
    coverage, data = _read_window(path, start, end)
    if data is None:
        return {"coverage": coverage}
    lines = _complete_lines(data)
    result = {"coverage": coverage, "markers": _markers(lines)}
    if any(VERSION_QUERY.search(line) for line in lines):
        result["console_response"] = True
    mode = frontend_mode(lines)
    if mode is not None:
        result["frontend_mode"] = mode
    check = last_mode_check(data)
    if check is not None:
        result["mode_check"] = check
    return result


if __name__ == "__main__":
    import argparse
    import json
    import sys
    import time

    parser = argparse.ArgumentParser(description=__doc__)
    watch = parser.add_mutually_exclusive_group(required=True)
    watch.add_argument("--watch-seconds", type=int)
    watch.add_argument("--watch-formation", action="store_true")
    watch.add_argument("--watch-pc-search", action="store_true")
    parser.add_argument("--broadcast-port", action="store_true")
    parser.add_argument("--lan-profile")
    parser.add_argument("--notify-ready", action="store_true")
    args = parser.parse_args()
    if args.broadcast_port and args.watch_seconds is None:
        parser.error("Use --broadcast-port with --watch-seconds")
    if not os.environ.get("LOCALAPPDATA") or (args.watch_seconds is not None and not 5 <= args.watch_seconds <= 120):
        parser.error("Use a Windows log window between 5 and 120 seconds")
    log = Path(os.environ["LOCALAPPDATA"]) / "Plutonium/storage/t5/main/console.log"
    if args.lan_profile is not None:
        if args.watch_seconds is None or args.broadcast_port:
            parser.error("Use --lan-profile only for timed log observation")
        try:
            log = lan_profile_log(args.lan_profile)
        except (ValueError, OSError, RuntimeError):
            sys.exit("Profil LAN invalide.")
    initial = begin(log)
    if initial is None:
        sys.exit("Journal T5 inaccessible.")
    if args.watch_formation or args.watch_pc_search:
        print("READY", flush=True)
        if sys.stdin.readline(7).rstrip("\r\n") == "STOP":
            classify = finish_pc_search if args.watch_pc_search else finish_formation
            print(json.dumps(classify(log, initial)), flush=True)
        sys.exit(0)
    if args.notify_ready:
        print("READY", flush=True)
    if args.broadcast_port:
        deadline = time.monotonic() + args.watch_seconds
        while True:
            check = broadcast_readback(log, initial)
            if (check["status"] != "incomplete" or time.monotonic() >= deadline
                    or check["coverage"] in ("over_limit", "log_changed", "unavailable")):
                break
            time.sleep(0.35)
        print(json.dumps({"mode": "broadcast_port", "readback": check}))
        sys.exit(0)
    if not args.notify_ready:
        print(f"Observation locale du journal pendant {args.watch_seconds} s. Aucune invitation automatique.",
              file=sys.stderr, flush=True)
    time.sleep(args.watch_seconds)
    print(json.dumps({"mode": "log_only", "client_log": finish(log, initial)}))
