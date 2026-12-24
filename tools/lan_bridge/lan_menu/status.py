"""Read a single local T5 menu snapshot. Never print data copied from the log."""

import re
import sys
from pathlib import Path


LIMIT = 128 * 1024
HEADER = b"execing zrfront.cfg from disk"
RESET = (
    b"execing zrfront.cfg", b"]exec zrfront", b"execing zrgroup.cfg",
    b"execing default_systemlink.cfg", b"execing default_xboxlive_sp.cfg",
    b"logfile opened", b"----- FS_Startup", b"----- CL_Shutdown", b"----- Server Shutdown",
    b"CL_Shutdown", b"CL_Disconnect", b"CL_Live_StopParty", b"CL_Live_StartPartyHost",
    b"Party_StopParty", b"PartyHost_StartParty", b"Calling Party_StopParty",
    b"Calling PartyHost_StartParty", b"Calling dwCreateSession",
    b"]xstartpartyhost", b"]xstopparty", b"]disconnect", b"]quit",
)
ORDER = (
    b"systemlink", b"onlinegame", b"shortversion", b"zombiemode", b"party_host",
    b"systemlinkparty", b"systemlinkpartyandhost", b"xblive_privatematch",
    b"ui_mapname", b"ui_gametype", b"party_maxplayers", b"ui_netSource", b"fs_game",
)
REPLY = re.compile(rb'"(\w+)"\s+is:\s+"([^"]*)"\s+default:\s+"[^"]*"')

UNKNOWN = "État indéterminé. Un nouveau relevé complet est nécessaire."
OTHER = "Le dernier relevé ne confirme pas le mode LAN de Kino."
READY = "Mode LAN de Kino sélectionné. Aucun groupe hébergé dans ce relevé."
HOST = "Hôte LAN de Kino confirmé au dernier relevé. Entrée des joueurs non vérifiée."
SCAN_READY = "Source locale 0 confirmée. F7 lance une recherche unique."
SCAN_TIME = "Heure de recherche locale présente. Vérifie les compteurs réseau séparément."
LIST_READY = "Source LAN 0 confirmée. Attends le signal pour actualiser."


def classify(values):
    if not (values[b"systemlink"] == values[b"zombiemode"] == b"1"
            and values[b"onlinegame"] == b"0" and values[b"ui_mapname"] == b"zombie_theater"
            and values[b"ui_gametype"] == b"zom" and values[b"party_maxplayers"] == b"4"
            and values[b"fs_game"] in (b"mods/t5zr_link", b"mods/t5zr_scan", b"mods/t5zr_party")):
        return OTHER
    flags = {values[key] for key in (b"party_host", b"systemlinkparty", b"systemlinkpartyandhost")}
    if values[b"fs_game"] == b"mods/t5zr_party":
        if values[b"ui_netSource"] != b"0":
            return OTHER
        if flags == {b"0"}:
            return LIST_READY
    if values[b"fs_game"] == b"mods/t5zr_scan":
        return SCAN_READY if values[b"ui_netSource"] == b"0" and flags == {b"0"} else OTHER
    if flags == {b"1"}:
        return HOST
    return READY if flags == {b"0"} else UNKNOWN


def status(data):
    result = UNKNOWN
    values = None
    for raw in data.splitlines(keepends=True):
        line = re.sub(rb"^(?:\^[0-9])+", b"", raw.strip())
        line = re.sub(rb"\^[0-9]$", b"", line).strip()
        if not raw.endswith(b"\n"):
            if line and (line.startswith(RESET) or any(marker.startswith(line) for marker in RESET)):
                return UNKNOWN
            continue
        if line == HEADER:
            result, values = UNKNOWN, {}
        elif line.startswith(RESET):
            result, values = UNKNOWN, None
        elif result in (SCAN_READY, LIST_READY) and line.startswith(b'"ui_lastServerRefresh_0"'):
            reply = REPLY.fullmatch(line)
            if reply and re.search(rb"\b\d{4}\s+\d{1,2}:\d{2}$", reply[2].removesuffix(b"^7")):
                result = SCAN_TIME
        elif values is not None:
            if not line or line.startswith(b"Domain is "):
                continue
            reply = REPLY.fullmatch(line)
            if not reply or reply[1] != ORDER[len(values)]:
                values = None
                continue
            values[reply[1]] = reply[2].removesuffix(b"^7")
            if len(values) == len(ORDER):
                result, values = classify(values), None
    return result


def host_report(data):
    """Only show a count from a completed LAN host readback in the frontend."""
    state = status(data)
    if state != HOST:
        return state
    snapshot = re.sub(rb"\^[0-9]", b"", data).rsplit(HEADER, 1)[-1]
    fields = {}
    for line in snapshot.split(b"\n")[:-1]:
        match = REPLY.fullmatch(line.strip())
        if not match:
            continue
        key, value = match.groups()
        if key in (b"fs_game", b"mapname", b"party_playerCount"):
            if key in fields:
                return state
            fields[key] = value
        if key == b"showpackets":
            count = fields.get(b"party_playerCount", b"")
            if (fields.get(b"fs_game") == b"mods/t5zr_party" and fields.get(b"mapname") == b"frontend"
                    and count in (b"1", b"2", b"3", b"4")):
                return f"Kino LAN · dernier relevé du groupe hôte {int(count)}/4. F6 pour actualiser."
            return state
    return state


def read_tail(path):
    with Path(path).open("rb") as stream:
        offset = max(0, stream.seek(0, 2) - LIMIT)
        stream.seek(offset)
        data = stream.read(LIMIT)
    # The first line of a bounded tail might start inside unrelated text.
    return data.partition(b"\n")[2] if offset else data


def read_status(path):
    return status(read_tail(path))


def main(args):
    if len(args) != 1:
        print("python -B status.py LOG", file=sys.stderr)
        return 2
    try:
        print(read_status(args[0]))
    except (OSError, ValueError):
        print("Lecture du journal impossible.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
