"""Stateless Kino party discovery. Callers verify the live host and own the sockets."""

import argparse
import base64
import ipaddress
import json
import re

if __package__:
    from . import discovery, relay, route_preview
else:
    import discovery, relay, route_preview


_SEARCH = discovery.FRAMED_GETINFO_PREFIX + discovery.lan_checksum(discovery.PARTY_QUERY)
_PUBLIC_ORDER = (b"challenge", b"protocol", *discovery.SHARED, b"hw")
SESSION_PORT = 3074


def to_pc_query(data):
    """Translate only the complete observed search, including direction and checksum."""
    return discovery.PARTY_QUERY if data == _SEARCH else None


def describe_public(packet):
    """Project known Kino discovery messages to public metadata only."""
    opaque = {"kind": "opaque"}
    if not isinstance(packet, bytes) or len(packet) > 1024:
        return opaque
    if packet in (_SEARCH, discovery.PARTY_QUERY, discovery.T5_QUERY):
        return {"kind": "search", "wire": "ps5" if packet == _SEARCH else "pc",
                "command": "getinfo xxx" if packet == discovery.T5_QUERY else "2getinfo xxx",
                "bytes": len(packet)}

    framed = packet.startswith(discovery.FRAMED_INFO_RESPONSE)
    if framed and not discovery.valid_lan_checksum(packet):
        return opaque
    try:
        data = packet[:-2] if framed else discovery.INFO_RESPONSE + discovery.party_body(packet)
        values = discovery.fields(data, framed=framed)
        clients, capacity = discovery.seats(values)
    except ValueError:
        return opaque
    protocol = discovery.PS5_PROTOCOL if framed else discovery.T5_PROTOCOL
    if (values.get(b"challenge") != discovery.SEARCH_LABEL
            or values.get(b"protocol") != str(protocol).encode("ascii")
            or not values.get(b"hostname") or not re.fullmatch(rb"[0-9]{1,3}", values.get(b"hw", b""))
            or values.get(b"mapname") != b"zombie_theater" or values.get(b"gametype") != b"zom"
            or capacity != 4):
        return opaque
    # Neither the hostname nor the size of its enclosing record is public here.
    return {"kind": "listing", "wire": "ps5" if framed else "pc", "protocol": protocol,
            "mapname": "zombie_theater", "gametype": "zom", "clients": clients, "capacity": capacity}


def pc_route(encoded, address, *, require_vacant):
    """Validate both PC addresses and both spare slots before rewriting a route."""
    local = ipaddress.IPv4Address(relay.lan_address(address))
    if local.is_loopback or not re.fullmatch(rb"[A-Za-z0-9+/]{34}==", encoded):
        raise ValueError("unexpected native route format")
    route = base64.b64decode(encoded, validate=True)
    port = SESSION_PORT.to_bytes(2, "little")
    if (base64.b64encode(route) != encoded or route[:6] != local.packed + port
            or route[10:12] != b"\0\0" or route[16:18] != b"\0\0"
            or not ipaddress.IPv4Address(route[18:22]).is_loopback or route[22:24] != port):
        raise ValueError("unexpected native route")
    empty = (bytes(6), b"\x00\xff\x00\xff\x00\x00")
    if require_vacant and (route[6:12] not in empty or route[12:18] not in empty):
        raise ValueError("unexpected occupied route slots")
    return route


def _native_fields(packet, address, *, connected, players):
    body = discovery.party_body(packet)
    fields = discovery.fields(discovery.INFO_RESPONSE + body, framed=False)
    expected = discovery.PARTY_PROFILE.copy()
    if connected:
        if fields.get(b"game") or not fields.get(b"hostname"):
            raise ValueError("unexpected connected profile")
        del expected[b"game"], expected[b"hostname"]
    if (any(fields.get(k) != v for k, v in expected.items())
            or fields.get(b"clients") != str(players).encode()
            or not re.fullmatch(rb"[0-9]{1,3}", fields.get(b"hw", b""))):
        raise ValueError("unexpected Kino LAN profile")

    # fields() checks the full list and rejects duplicate names before
    # reducing private values to presence. Only take the three originals.
    parts = body.split(b"\\")
    invitation = {k.lower(): v for k, v in zip(parts[::2], parts[1::2])
                  if k.lower() in discovery.SESSION}
    if (not re.fullmatch(rb"[0-9A-Fa-f]{16}", invitation.get(b"secid", b""))
            or not re.fullmatch(rb"[0-9A-Fa-f]{32}", invitation.get(b"seckey", b""))):
        raise ValueError("unexpected party invitation shape")
    if connected:
        validate_connected_route(invitation.get(b"hostaddr", b""), address)
    else:
        pc_route(invitation.get(b"hostaddr", b""), address, require_vacant=True)
    return fields, invitation


def validate_pc_listing(packet, address, players):
    """Validate the connected host without re-encoding its native discovery reply."""
    if type(players) is not int or players not in (1, 2):
        raise ValueError("unexpected initial occupancy")
    _native_fields(packet, address, connected=True, players=players)


def to_console_listing(packet, address, port, *, public_only=False, connected=False):
    """Encode the isolated 1/4 party or the explicitly selected connected 2/4 party.

    The caller checks the native host's route and session freshness. The two
    invitation fields stay opaque and are omitted entirely in a public preview.
    """
    if type(public_only) is not bool or type(connected) is not bool:
        raise ValueError("invalid public preview flag")
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("invalid LAN port")
    fields, invitation = _native_fields(packet, address, connected=connected, players=2 if connected else 1)
    if connected:
        # A connected hostname may identify a player. Omit it from console announcements.
        fields[b"hostname"] = b"T5ZR-Amis"
    base = _console_envelope(fields)
    if public_only:
        return base + discovery.lan_checksum(base[2:])
    base += b"\\seckey\\" + invitation[b"seckey"] + b"\\secid\\" + invitation[b"secid"]
    return route_preview.with_endpoint(base, (address, port))


def _console_envelope(fields):
    values = {**fields, b"protocol": str(discovery.PS5_PROTOCOL).encode("ascii")}
    return discovery.FRAMED_INFO_RESPONSE + b"\\".join(
        item for key in _PUBLIC_ORDER for item in (key, values[key]))


def validate_connected_route(encoded, address):
    """Only slot one is usable. Discard the fourth slot, even if routable."""
    host = ipaddress.IPv4Address(relay.lan_address(address))
    if host.is_loopback or not re.fullmatch(rb"[A-Za-z0-9+/]{34}==", encoded):
        raise ValueError("invalid connected route")
    raw = base64.b64decode(encoded, validate=True)
    empty = (bytes(6), b"\x00\xff\x00\xff\x00\x00")
    if (base64.b64encode(raw) != encoded or raw[:6] != host.packed + SESSION_PORT.to_bytes(2, "little")
            or raw[6:12] not in empty or raw[12:18] not in empty
            or raw[22:24] == bytes(2) or ipaddress.IPv4Address(raw[18:22]).is_loopback):
        raise ValueError("unexpected connected route")


def demo():
    """Use the observed public search and a fictional two-player PC listing."""
    search = bytes.fromhex("0004 ffffffff 32676574696e666f 20 787878 ff55")
    pc_query = to_pc_query(search)
    native = (discovery.INFO_RESPONSE + rb"challenge\xxx\protocol\3141\hostname\T5ZR-Amis"
              rb"\mapname\zombie_theater\clients\2\com_maxclients\4\gametype\zom\hw\1")
    base = _console_envelope(discovery.fields(native, framed=False))
    preview = base + discovery.lan_checksum(base[2:])
    return {"ps5_search": describe_public(search), "pc_search": describe_public(pc_query),
            "synthetic_pc_listing": describe_public(native), "ps5_preview": describe_public(preview),
            "network_used": False, "session_translated": False, "compatibility_established": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--demo", required=True, action="store_true",
                        help="Décoder une recherche publique et une fiche fictive hors ligne.")
    parser.parse_args()
    print(json.dumps(demo(), indent=2))
