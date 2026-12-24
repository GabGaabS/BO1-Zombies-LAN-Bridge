"""Stateless Kino party discovery. Callers verify the live host and own the sockets."""

import base64
import ipaddress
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


def to_console_listing(packet, address, port, *, public_only=False):
    """Encode the current 1/4 party for a caller-selected local endpoint.

    The caller checks the native host's route and session freshness. The two
    invitation fields stay opaque and are omitted entirely in a public preview.
    """
    if type(public_only) is not bool:
        raise ValueError("invalid public preview flag")
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("invalid LAN port")
    body = discovery.party_body(packet)
    fields = discovery.fields(discovery.INFO_RESPONSE + body, framed=False)
    if (any(fields.get(k) != v for k, v in discovery.PARTY_PROFILE.items())
            or fields.get(b"clients") != b"1"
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
    pc_route(invitation.get(b"hostaddr", b""), address, require_vacant=True)

    fields[b"protocol"] = str(discovery.PS5_PROTOCOL).encode("ascii")
    base = discovery.FRAMED_INFO_RESPONSE + b"\\".join(
        item for key in _PUBLIC_ORDER for item in (key, fields[key]))
    if public_only:
        return base + discovery.lan_checksum(base[2:])
    base += b"\\seckey\\" + invitation[b"seckey"] + b"\\secid\\" + invitation[b"secid"]
    return route_preview.with_endpoint(base, (address, port))
