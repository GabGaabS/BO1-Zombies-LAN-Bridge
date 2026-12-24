"""Wire formats observed during BO1 Zombies discovery. No networking or session keys."""

import re
import struct


T5_PROTOCOL = 3141
PS5_PROTOCOL = 3145
OOB = b"\xff" * 4
SEARCH_LABEL = b"xxx"
# Local diagnostic limit, not a timeout specified by either game.
WINDOW_SECONDS = 2
T5_QUERY = OOB + b"getinfo " + SEARCH_LABEL
PARTY_QUERY = OOB + b"2getinfo " + SEARCH_LABEL
FRAMED_GETINFO_PREFIX = b"\x00\x04" + PARTY_QUERY
INFO_RESPONSE = OOB + b"infoResponse\n"
FRAMED_INFO_RESPONSE = b"\x04\x00" + INFO_RESPONSE + b"\\"
SHARED = (b"hostname", b"mapname", b"clients", b"com_maxclients", b"gametype")
SESSION = (b"secid", b"seckey", b"hostaddr")
PS5_FIELDS = frozenset((*SHARED, *SESSION, b"hw", b"challenge", b"protocol"))
PARTY_PORT = 28964
PARTY_PROFILE = {
    b"hostname": b"T5ZR-LAN", b"game": b"mods/t5zr_party",
    b"protocol": str(T5_PROTOCOL).encode(), b"challenge": SEARCH_LABEL,
    b"mapname": b"zombie_theater", b"gametype": b"zom", b"com_maxclients": b"4",
}


def party_body(packet):
    """Normalize only the separators observed on native T5 PC party listings."""
    if not packet.startswith(INFO_RESPONSE) or len(packet) > 1024:
        raise ValueError("unexpected T5 party envelope")
    body = packet[len(INFO_RESPONSE):].removeprefix(b"\\").removesuffix(b"\x00").removesuffix(b"\n")
    if re.search(rb"[\r\n\x00]", body):
        raise ValueError("unexpected T5 party terminator")
    return body


def internet_checksum(data):
    """RFC 1071 network byte order. The zero pad is not transmitted."""
    total = sum(word for (word,) in struct.iter_unpack("!H", data + b"\x00" * (len(data) % 2)))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (0xFFFF - total).to_bytes(2, "big")


def lan_checksum(data):
    """BO1 LAN leaves the final unpaired byte in the low half of its word."""
    if len(data) % 2:
        data = data[:-1] + b"\x00" + data[-1:]
    return internet_checksum(data)


def valid_lan_checksum(packet):
    """The two directional bytes are outside the summed UDP application data."""
    return (8 <= len(packet) <= 1024 and packet[2:6] == OOB
            and packet[-2:] == lan_checksum(packet[2:-2]))


def t5_query(request):
    """Match the search shape. Checked discovery also calls valid_lan_checksum."""
    if len(request) == len(FRAMED_GETINFO_PREFIX) + 2 and request.startswith(FRAMED_GETINFO_PREFIX):
        return T5_QUERY
    return None


def followup_kind(data):
    """Only recognize complete, previously observed messages. No opaque payload parsing."""
    if t5_query(data) is not None:
        return "repeat_search"
    if data == OOB + b"disconnect":
        return "direct_disconnect"
    if data == OOB + b"connectReq":
        return "direct_connect_request"
    return "other"


def number(value, *, maximum=2**31 - 1, minimum=1):
    if not re.fullmatch(rb"0|[1-9][0-9]{0,9}", value):
        raise ValueError("invalid numeric field")
    result = int(value)
    if not minimum <= result <= maximum:
        raise ValueError("numeric field out of range")
    return result


def fields(data, *, framed):
    """Read alternating keys/values. Reduce session fields to presence immediately."""
    header = FRAMED_INFO_RESPONSE if framed else INFO_RESPONSE
    if len(data) > 1024 or not data.startswith(header):
        raise ValueError("unexpected discovery envelope")
    parts = data[len(header):].split(b"\\")
    if len(parts) % 2 or not 2 <= len(parts) <= 64:
        raise ValueError("expected bounded key/value pairs")
    result = {}
    for key, value in zip(parts[::2], parts[1::2]):
        if not re.fullmatch(rb"[A-Za-z_][A-Za-z0-9_]{0,30}", key):
            raise ValueError("invalid field name")
        key = key.lower()
        if key in result:
            raise ValueError("duplicate discovery field")
        if key in SESSION:
            # Keep even an unknown native suffix opaque. Never return the value.
            result[key] = bool(value)
        else:
            if any(c < 32 or c == 127 for c in value):
                raise ValueError("unexpected control character")
            result[key] = value
    if b"protocol" in result:
        number(result[b"protocol"])
    return result


def seats(values):
    capacity = number(values.get(b"com_maxclients", b""), maximum=4)
    return number(values.get(b"clients", b""), minimum=0, maximum=capacity), capacity


def session_summary(values):
    """Describe the observed shape only. Presence cannot establish validity."""
    present = [k.decode() for k in SESSION if values.get(k)]
    empty = [k.decode() for k in SESSION if k in values and not values[k]]
    missing = [k.decode() for k in SESSION if k not in values]
    return {
        "state": ("absent" if len(missing) == len(SESSION) else
                  "partial" if empty or missing else "present_unverified"),
        "present": present, "empty": empty, "missing": missing,
    }


def describe(data, *, framed, log_protocol=None):
    """Return a shareable projection without names, addresses or opaque field values."""
    values = fields(data, framed=framed)
    if (not values.get(b"hostname") or values.get(b"mapname") != b"zombie_theater"
            or values.get(b"gametype") != b"zom"):
        raise ValueError("expected Kino Zombies")
    clients, capacity = seats(values)
    version = number(values[b"protocol"]) if b"protocol" in values else None
    if framed and version is None:
        raise ValueError("missing protocol")
    if (framed or b"challenge" in values) and values.get(b"challenge") != SEARCH_LABEL:
        raise ValueError("missing or wrong public search label")
    if log_protocol is not None:
        if framed or type(log_protocol) is not int or not 1 <= log_protocol <= 2**31 - 1:
            raise ValueError("invalid T5 protocol source")
        if version is not None and version != log_protocol:
            raise ValueError("wire and log versions disagree")
    return {
        "envelope": "framed" if framed else "direct",
        "protocol": version if version is not None else log_protocol,
        "protocol_source": "wire" if version is not None else "log" if log_protocol else "unknown",
        "clients": clients, "capacity": capacity,
        "missing_ps5_fields": sorted(k.decode() for k in PS5_FIELDS if not values.get(k)),
        "session": session_summary(values),
    }
