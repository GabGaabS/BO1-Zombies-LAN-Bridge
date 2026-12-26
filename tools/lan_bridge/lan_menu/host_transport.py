"""Verify the same local game during a manual transport change after discovery."""

import ctypes
import re
import select
import socket
import struct
import time

if __package__:
    from . import status
    from .. import party_events
else:
    import status
    import party_events


def owner_from_table(table, *, game_port=28964):
    """IPv4 MIB_UDPTABLE_OWNER_PID. Reject duplicate or interface-specific bindings."""
    if game_port not in (28960, 28964):
        raise ValueError("Port de jeu inattendu.")
    row = struct.Struct("<III")
    if len(table) < 4:
        raise ValueError("Table UDP manquante.")
    count, = struct.unpack_from("<I", table)
    if count > (len(table) - 4) // row.size:
        raise ValueError("Table UDP tronquée.")
    found = {}
    for i in range(count):
        address, raw, pid = row.unpack_from(table, 4 + i * row.size)
        port = socket.ntohs(raw & 65535)
        if port in (3074, game_port):
            if address or not pid or port in found:
                raise ValueError("Propriétaire UDP ambigu.")
            found[port] = pid
    if len(found) != 2 or found[3074] != found[game_port]:
        raise ValueError("Les deux ports du jeu ne sont plus réunis.")
    return found[3074]


def local_owner(*, game_port=28964):
    read = ctypes.WinDLL("iphlpapi").GetExtendedUdpTable
    size = ctypes.c_uint32()
    buf = None
    for _ in range(4):
        # UDP_TABLE_OWNER_PID = 1. Enumerate local sockets, never probe the LAN.
        code = read(buf, ctypes.byref(size), False, socket.AF_INET, 1, 0)
        if not code and buf is not None:
            return owner_from_table(buf.raw, game_port=game_port)
        if code != 122 or not 4 <= size.value <= 16 * 1024 * 1024:
            break
        buf = ctypes.create_string_buffer(size.value)
    raise ValueError("Impossible de vérifier les ports du jeu.")


def read_transport(data, selected):
    if status.status(data) != status.HOST:
        raise ValueError("Salon LAN non confirmé.")
    latest = re.sub(rb"\^[0-9]", b"", data.rsplit(status.HEADER, 1)[-1])
    fields = {}
    for line in latest.split(b"\n")[:-1]:
        match = status.REPLY.fullmatch(line.strip())
        if match:
            key, value = match.groups()
            if key in fields:
                raise ValueError("Relevé de transport ambigu.")
            fields[key] = value
    expected = {b"mapname": b"frontend", b"sv_hostname": selected.encode("ascii"),
                b"fs_game": b"mods/t5zr_party", b"party_playerCount": b"1",
                b"net_port": b"28964", b"net_noudp": b"0", b"showpackets": b"0"}
    if any(fields.get(k) != v for k, v in expected.items()):
        raise ValueError("Relevé incomplet ou salon modifié.")
    return fields.get(b"com_useRawUDP")


class TransportCheck:
    """Only for the calibrated Windows observer, after the normal live lobby checks."""

    def __init__(self, path, selected):
        self.path, self.selected = path, selected
        self.pid = local_owner()
        if read_transport(status.read_tail(path), selected) != b"1":
            raise ValueError("Relire le salon avec com_useRawUDP 1 avant la recherche.")

    def changed(self):
        if local_owner() != self.pid:
            raise ValueError("Propriétaire du salon modifié.")
        coverage, data = party_events._read_window(self.path, self.start)
        if coverage in ("no_writes", "no_complete_lines"):
            return False
        if coverage != "complete_lines":
            raise ValueError("Journal du salon remplacé ou inaccessible.")
        # A fresh exec is expected, but no intervening restart or party change.
        resets = tuple(x for x in status.RESET if b"zrfront" not in x)
        lines = party_events._complete_lines(data)
        if any(line.strip().startswith(resets) for line in lines) or data.count(status.HEADER) > 1:
            raise ValueError("Changement de groupe ou relevé répété.")
        if status.HEADER not in data or not any(line.strip().startswith(b'"showpackets"') for line in lines):
            return False
        return read_transport(data, self.selected) == b"0"

    def wait(self, endpoint, cutoff):
        self.start = party_events.begin(self.path)
        if not self.start or self.start.partial_line:
            raise ValueError("Début de mesure incertain.")
        print("Sans X : sur le fixe, com_useRawUDP 0 puis exec zrfront.cfg. Attendre le signal.", flush=True)
        while time.monotonic() < cutoff:
            if select.select([endpoint], [], [], 0)[0]:
                raise ValueError("Datagramme reçu avant confirmation du changement. Aucun transfert.")
            if self.changed():
                print("Même salon LAN, transport 0 confirmé. Une sélection avec X.", flush=True)
                return
            time.sleep(0.1)
        raise ValueError("Aucun changement confirmé à temps.")

    def check(self):
        if not self.changed():
            raise ValueError("Le changement de transport n’est plus confirmé.")
