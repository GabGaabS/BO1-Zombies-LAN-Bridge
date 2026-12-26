"""One local, operator-confirmed 2getinfo check on the connected Windows client."""

import argparse
import base64
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import time

if __package__:
    from . import discovery, party_codec, party_events, relay
    from .lan_menu import host_transport, status
else:
    import sys
    import discovery, party_codec, party_events, relay
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lan_menu"))
    import host_transport, status


PORT = 28960
# No user-supplied command, PID or destination. Reuse the normal host checks for
# the current log, game interface and last DW binding. Exclude the LAN profile.
_CHECK = r"""
$ErrorActionPreference = 'Stop'
$info = & (Join-Path $PWD 'Get-T5ZRHost.ps1') -CheckSessionAddress
if ($info.Port -ne 28960 -or $info.Mod -ne '' -or $info.SessionAddressMatches -ne $true) { exit 1 }
$exe = Join-Path $env:LOCALAPPDATA 'Plutonium\bin\plutonium-bootstrapper-win32.exe'
$game = @(Get-Process -Name 'plutonium-bootstrapper-win32' | Where-Object {
    $_.Path -eq $exe -and $_.MainWindowTitle -cmatch '^Plutonium T5 Co-Op \(r[0-9]+\)$'
})
if ($game.Count -ne 1) { exit 1 }
$nic = @(Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred -IPAddress $info.Address |
    Where-Object { !$_.SkipAsSource })
if ($nic.Count -ne 1) { exit 1 }
$ports = @(Get-NetUDPEndpoint -LocalPort 3074,28960 | Where-Object { $_.LocalAddress -notlike '*:*' })
if ($ports.Count -ne 2 -or $ports.LocalPort -notcontains 3074 -or $ports.LocalPort -notcontains 28960 -or
    @($ports | Where-Object { $_.OwningProcess -ne $game[0].Id -or $_.LocalAddress -ne '0.0.0.0' }).Count -or
    $game[0].HasExited) { exit 1 }
@($info.Address, $nic[0].PrefixLength, $nic[0].InterfaceIndex, $game[0].Id,
    $game[0].StartTime.ToUniversalTime().Ticks) | ConvertTo-Json -Compress
"""


def private_ip(value):
    ip = ipaddress.IPv4Address(relay.lan_address(value))
    if ip.is_loopback:
        raise ValueError("interface")
    return ip


def snapshot():
    if os.name != "nt":
        raise ValueError("Windows")
    # Prefer the normal pwsh installation when present. Keep the system's
    # configured script policy for both shells.
    shell = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PowerShell/7/pwsh.exe"
    if not shell.is_file():
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", _CHECK],
                            cwd=Path(__file__).resolve().parents[1], timeout=20,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError("host")
    address, prefix, index, pid, started = json.loads(result.stdout)
    ip = private_ip(address)
    if not all(type(v) is int and v > 0 for v in (index, pid, started, prefix)) or not 24 <= prefix <= 30:
        raise ValueError("interface")
    net = ipaddress.IPv4Network((ip, prefix), strict=False)
    if ip in (net.network_address, net.broadcast_address):
        raise ValueError("host address")
    return str(ip), prefix, index, pid, started


def route_shape(encoded, address):
    """Report only the address family of each slot and its game port class."""
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError:
        return "invalid"
    if len(raw) not in (25, 37) or base64.b64encode(raw) != encoded:
        return "unknown"
    host = private_ip(address)
    slots = []
    for i in range(0, len(raw) - 1, 6):
        ip = ipaddress.IPv4Address(raw[i:i + 4])
        port = int.from_bytes(raw[i + 4:i + 6], "little")
        kind = ("host" if ip == host else "unused" if raw[i:i + 6] in (bytes(6), b"\0\xff\0\xff\0\0")
                else "loopback" if ip.is_loopback else "other")
        slots.append([kind, "session" if port == 3074 else "zero" if not port else "other"])
    return slots


def summarize(packet, address=None):
    """Only public categories leave the parser. Never return names or field values."""
    try:
        body = discovery.party_body(packet)
        data = discovery.INFO_RESPONSE + body
        values = discovery.fields(data, framed=False)
        if values.get(b"challenge") != discovery.SEARCH_LABEL:
            raise ValueError("query")
        clients, capacity = discovery.seats(values)
    except ValueError:
        return {"result": "unrecognized_listing"}
    result = {
        "result": "listing",
        "kino_zombies": values.get(b"mapname") == b"zombie_theater" and values.get(b"gametype") == b"zom",
        "t5_protocol": values.get(b"protocol") == str(discovery.T5_PROTOCOL).encode("ascii"),
        "players": clients,
        "capacity": capacity,
        "session_fields": discovery.session_summary(values),
    }
    if address is not None:
        parts = body.split(b"\\")
        route = next((v for k, v in zip(parts[::2], parts[1::2]) if k.lower() == b"hostaddr"), b"")
        try:
            party_codec.pc_route(route, address, require_vacant=True)
            result["matches_isolated_route"] = True
        except ValueError:
            result["matches_isolated_route"] = False
        result["route_shape"] = route_shape(route, address)
        result["unmodded"] = not values.get(b"game")
    return result


_LAN = ((b"onlinegame", b"0"), (b"systemlink", b"1"), (b"com_useRawUDP", b"1"))


def _online(players):
    if type(players) is not int or players not in (1, 2):
        raise ValueError("unexpected initial occupancy")
    return ((b"com_useRawUDP", b"0"), (b"onlinegame", b"1"), (b"systemlink", b"0"),
            (b"party_playerCount", str(players).encode()), (b"party_host", b"1"))


_BREAKS = tuple(party_events.PATTERNS[name] for name in (
    "connect_party_called", "join_attempt", "joined_lobby", "session_create_nonzero",
    "session_status_unavailable", "inactive_party", "invite_accepted", "session_lookup"))
_CHANGES = status.RESET + (
    b"Loading fastfile 'zombie_", b"]map ", b"]devmap ", b"SessionID changed as well",
    b"Failed to retrieve session update status", b"DW session update error ",
    b"EXE_ERROR_MODIFYING_SESSION", b"Party migration failed")


def _check_party(line, *, published=False):
    # A successful background update is normal even in an idle online party.
    if (line.startswith(_CHANGES) or any(p.match(line) for p in _BREAKS)
            or (not published and party_events.PATTERNS["member_accepted"].match(line))):
        raise ValueError("changed party")


def raw_window(data, *, lan=False):
    """Wait for the ordered console replies from this switch only."""
    expected = _LAN if lan else _LAN[-1:]
    index = 0
    for raw in party_events._complete_lines(data):
        line = raw.strip()
        _check_party(line)
        if line.startswith((b"]com_useRawUDP 0", b"]systemlink ", b"]onlinegame 1")):
            raise ValueError("changed party or transport")
        entry = status.REPLY.fullmatch(line)
        if entry and any(entry[1] == name for name, _ in expected):
            if index == len(expected) or entry.groups() != expected[index]:
                raise ValueError("unexpected LAN readback")
            index += 1
    return index == len(expected) and data.endswith(b"\n")


def log_path():
    return Path(os.environ["LOCALAPPDATA"]) / "Plutonium/storage/t5/main/console.log"


def await_raw(pid, *, lan=False):
    path = log_path()
    start = party_events.begin(path)
    if not start or start.partial_line:
        raise ValueError("incomplete log")
    modes = "onlinegame 0, systemlink 1, " if lan else ""
    print(f"PRÊT · attente de la lecture de {modes}com_useRawUDP 1 · 90 s", flush=True)
    end = time.monotonic() + 90
    while time.monotonic() < end:
        coverage, data = party_events._read_window(path, start)
        if coverage == "complete_lines":
            if raw_window(data, lan=lan):
                if host_transport.local_owner(game_port=PORT) != pid:
                    raise ValueError("changed game")
                return path, start
        elif coverage not in ("no_writes", "no_complete_lines"):
            raise ValueError("changed log")
        time.sleep(0.05)
    raise ValueError("no transport readback")


def _online_replies(data, *, published=False, players=2):
    expected = dict(_online(players))
    for index, raw in enumerate(party_events._complete_lines(data)):
        line = raw.strip()
        _check_party(line, published=published)
        if line.startswith((b"]onlinegame ", b"]systemlink ", b"]com_useRawUDP ")):
            raise ValueError("changed party")
        reply = status.REPLY.fullmatch(line)
        if not reply or reply[1] not in expected:
            continue
        if published and reply.groups() == (b"party_playerCount", str(players + 1).encode()):
            expected[reply[1]] = reply[2]
        if reply[2] != expected[reply[1]]:
            raise ValueError("unexpected host state")
        yield index, reply[1], reply[2]


def restored_party(path, sent, *, until=None, players=2):
    """Require a full ordered readback and stable occupancy until publication."""
    expected = _online(players)
    coverage, data = party_events._read_window(path, sent, until)
    if coverage in ("no_writes", "no_complete_lines"):
        return False
    if coverage != "complete_lines":
        raise ValueError("unreliable game log")
    index = 0
    for _, name, value in _online_replies(data, players=players):
        if index < len(expected):
            if (name, value) != expected[index]:
                raise ValueError("unexpected return sequence")
            index += 1
    return index == len(expected) and data.endswith(b"\n")


def after_listing(path, published, *, players=2):
    """Allow one new player only after sending. A count cannot identify who joined."""
    coverage, data = party_events._read_window(path, published)
    if coverage == "no_writes":
        return None
    if coverage != "complete_lines" or not data.endswith(b"\n"):
        raise ValueError("unreliable game log")
    count = None
    for _, name, value in _online_replies(data, published=True, players=players):
        if name == b"party_playerCount":
            count = int(value)
    return count


def _check_window(path, start, sent, lan):
    if not sent or sent.partial_line or start.identity != sent.identity:
        raise ValueError("uncertain query boundary")
    coverage, prior = party_events._read_window(path, start, sent)
    if coverage != "complete_lines" or not raw_window(prior, lan=lan):
        raise ValueError("closed transport window")


def dispatch_report(path, start, sent, address, *, lan=False):
    """Classify a local dispatch only between confirmed transport readbacks."""
    _check_window(path, start, sent, lan)
    coverage, data = party_events._read_window(path, sent)
    if coverage not in ("complete_lines", "no_writes"):
        raise ValueError("incomplete dispatch window")
    result = {"local_dispatch": 0, "not_host_markers": 0, "raw_restored": False}
    for raw in party_events._complete_lines(data or b""):
        line = raw.strip()
        _check_party(line)
        entry = party_events.MODE_VALUE.fullmatch(line)
        if entry and entry[1] == b"com_useRawUDP":
            if entry[2] != b"0":
                raise ValueError("repeated transport change")
            result["raw_restored"] = True
        if not result["raw_restored"]:
            if (party_events.PATTERNS["lan_party_query"].fullmatch(line)
                    and line.split()[-1] == address.encode("ascii")):
                result["local_dispatch"] += 1
            if party_events.PATTERNS["getinfo_not_host"].search(line):
                result["not_host_markers"] += 1
    return result


def probe(*, on_raw_window=False, on_lan_window=False, verified_party=None, previous=None,
          players=2, pc_guest=None):
    _online(players)
    if pc_guest is not None:
        if previous is not None or not on_lan_window or verified_party is None:
            raise ValueError("native PC guest requires a single verified LAN window")
    elif players != 2:
        raise ValueError("expected two players for the console trial")
    if on_lan_window and on_raw_window:
        raise ValueError("ambiguous trigger")
    if (verified_party is not None or previous is not None) and not on_lan_window:
        raise ValueError("LAN readbacks required")
    triggered = on_raw_window or on_lan_window
    before = snapshot()
    if pc_guest is not None:
        from .lan_menu.select_host import lan_pair
        if before[1] != 24:
            raise ValueError("expected private /24")
        lan_pair(before[0], pc_guest)
    if previous is not None and before != previous[0]:
        raise ValueError("different client between windows")
    address = before[0]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as guard, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        # A local bind confirms the destination. The route lookup sends no data.
        # Windows can send the game's broadcast reply through another interface.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            route.connect(("255.255.255.255", PORT))
            outgoing = str(private_ip(route.getsockname()[0]))
        guard.bind((address, 0))
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        if triggered:
            path, start = await_raw(before[3], lan=on_lan_window)
            if previous is not None and not restored_party(path, previous[1], until=start):
                raise ValueError("unverified interval between windows")
        # Never queue broadcasts during the operator's 90-second wait.
        listener.bind(("0.0.0.0", 0))
        if triggered:
            sent = party_events.begin(path)
            _check_window(path, start, sent, on_lan_window)
        if listener.sendto(discovery.PARTY_QUERY, (address, PORT)) != len(discovery.PARTY_QUERY):
            raise ValueError("incomplete send")
        end = time.monotonic() + discovery.WINDOW_SECONDS
        result = {"result": "timeout"}
        for _ in range(32):
            left = end - time.monotonic()
            if left <= 0:
                break
            listener.settimeout(left)
            try:
                packet, (source, port) = listener.recvfrom(1025)
            except socket.timeout:
                break
            if port != PORT or source not in (address, outgoing) or not packet.startswith(discovery.INFO_RESPONSE):
                continue
            result = summarize(packet, address)
            result["source"] = "game_interface" if source == address else "other_local_interface"
            received = time.monotonic()
            break
        else:
            result = {"result": "traffic_limit"}
    if triggered:
        # A local broadcast often arrives before the console has finished wait.
        if on_lan_window:
            while time.monotonic() < end and not restored_party(path, sent, players=players):
                time.sleep(.05)
            result["online_host_restored"] = restored_party(path, sent, players=players)
        result.update(dispatch_report(path, start, sent, address, lan=on_lan_window))
    if snapshot() != before:
        raise ValueError("changed host")
    if (verified_party is not None and result["result"] == "listing"
            and result["online_host_restored"] and result["raw_restored"]
            and result["players"] == players and result["capacity"] == 4 and result["kino_zombies"]
            and result["t5_protocol"] and result["unmodded"]
            and result["session_fields"]["state"] == "present_unverified"):
        result["pc_discovery"] = {"query": party_codec.describe_public(discovery.PARTY_QUERY),
                                  "reply": party_codec.describe_public(packet)}
        result["trial"] = verified_party(packet, before, sent, received)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--confirm-connected-kino", action="store_true", required=True,
                        help="Confirmer le salon privé Kino du fixe. BO1 peut diffuser sa fiche sur le LAN.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--on-raw-window", action="store_true",
                       help="Attendre une lecture fraîche de com_useRawUDP à 1. Aucun réglage automatique.")
    modes.add_argument("--on-lan-window", action="store_true",
                       help="Attendre onlinegame 0, systemlink 1 puis com_useRawUDP 1. Aucun réglage automatique.")
    args = parser.parse_args(argv)
    try:
        result = probe(on_raw_window=args.on_raw_window, on_lan_window=args.on_lan_window)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        parser.error("Mesure invalide. Vérifier le client connecté, ses ports et son interface de jeu.")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
