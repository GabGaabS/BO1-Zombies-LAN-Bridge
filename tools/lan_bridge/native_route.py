"""Linux only. Measure the destination of a single native BO1 discovery reply."""

import argparse
import ipaddress
import json
import re
import select
import socket
import sys
import time

if __package__:
    from . import discovery
else:
    import discovery


PORT = 17476
PKTINFO = getattr(socket, "IP_PKTINFO", 8)  # Linux in_pktinfo, Python <3.14


def destination(controls, local, network):
    for level, kind, value in controls:
        if (level, kind) == (socket.IPPROTO_IP, PKTINFO) and len(value) == 12:
            target = socket.inet_ntoa(value[8:12])
            if target == local:
                return "unicast"
            if target == str(network.broadcast_address):
                return "directed_broadcast"
            if target == "255.255.255.255":
                return "limited_broadcast"
    return "unknown"


def word_layout(payload):
    """Distinguish common word-alignment conventions for odd byte counts."""
    data = payload[2:-2]
    if discovery.internet_checksum(data) == payload[-2:]:
        return "network"
    if len(data) % 2:
        for name, padded in (("low_byte", data[:-1] + b"\0" + data[-1:]),
                            ("full_words", data[:-1])):
            if discovery.internet_checksum(padded) == payload[-2:]:
                return name
    return "unknown"


def listing_shape(payload):
    """Compare framing with the bridge without reporting any field value or name length."""
    if not discovery.valid_lan_checksum(payload):
        return None
    message = payload[:-2]
    info = discovery.describe(message, framed=True)
    if info["protocol"] != discovery.PS5_PROTOCOL or info["missing_ps5_fields"]:
        return None
    parts = message[len(discovery.FRAMED_INFO_RESPONSE):].split(b"\\")
    keys = [k.lower() for k in parts[::2]]
    values = dict(zip(keys, parts[1::2]))
    return {
        "bridge_order": keys == [b"challenge", b"protocol", *discovery.SHARED, b"hw",
                                 b"seckey", b"secid", b"hostaddr"],
        "reference_format_matches": bool(re.fullmatch(rb"[0-9a-fA-F]{16}", values[b"secid"])),
        "invitation_width_matches": len(values[b"seckey"]) == 32,
        "route_format_matches": bool(re.fullmatch(rb"[a-zA-Z0-9+/]{50}==", values[b"hostaddr"])),
        "fixed_size": len(payload) - len(values[b"hostname"]) - len(values[b"hw"]),
    }


def layout(payload):
    checked = discovery.valid_lan_checksum(payload)
    alignment = word_layout(payload)
    message = payload[:-2] if alignment != "unknown" else payload
    fields = discovery.fields(message, framed=True)
    info = discovery.describe(message, framed=True)
    if (info["clients"], info["capacity"]) != (1, 4):
        raise ValueError("unexpected seats")
    keys = message[len(discovery.FRAMED_INFO_RESPONSE):].split(b"\\")[::2]
    return {"size": len(payload), "protocol": info["protocol"], "reply_checksum": checked,
            "word_layout": alignment, "comparison": listing_shape(payload),
            "order": [k.decode("ascii") if k.lower() in discovery.PS5_FIELDS else "other" for k in keys],
            "session": info["session"]["state"], "hw_present": bool(fields.get(b"hw")),
            "ending": ("crlf" if payload.endswith(b"\r\n") else "lf" if payload.endswith(b"\n")
                       else "nul" if payload.endswith(b"\0") else "nonprintable"
                       if any(x < 32 or x > 126 for x in payload[-2:]) else "printable")}


def receive(sock, peer, local, network, deadline):
    for _ in range(128):
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([sock], [], [], left)[0]:
            return
        data, control, flags, source = sock.recvmsg(1024, socket.CMSG_SPACE(12))
        if time.monotonic() >= deadline:
            return
        if source == peer and not flags:
            yield data, destination(control, local, network)


def measure(sock, peer, local, network):
    print("Ouvrir la liste LAN puis actualiser deux fois (60 s).", flush=True)
    start = time.monotonic()
    sample = None
    for packet, route in receive(sock, peer, local, network, start + 60):
        if (route not in ("directed_broadcast", "limited_broadcast") or not discovery.t5_query(packet)
                or not discovery.valid_lan_checksum(packet)):
            return {"result": "unexpected_search"}
        if sample is None:
            sample = packet
            first = time.monotonic()
            search_route = route
        elif packet != sample or route != search_route:
            return {"result": "inconsistent"}
        else:
            break
    else:
        return {"result": "no_pair"}
    print("Deux recherches reconnues. Salon Kino 1/4 ouvert ? o pour une seule diffusion.", flush=True)
    if input().strip() != "o" or time.monotonic() - first >= 90:
        return {"result": "cancelled_or_expired"}
    # Drop queued searches. Only a fresh response is relevant.
    for _ in range(128):
        if not select.select([sock], [], [], 0)[0]:
            break
        sock.recv(1024)
    else:
        return {"result": "queue_busy"}
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sent = time.monotonic()
    if sent - first >= 90:
        return {"result": "cancelled_or_expired"}
    sock.sendto(sample, (str(network.broadcast_address), PORT))
    for data, route in receive(sock, peer, local, network, sent + 4):
        if data.startswith(discovery.FRAMED_INFO_RESPONSE):
            delay = round((time.monotonic() - sent) * 1000)
            return {"result": "kino", "search": search_route, "reply": route,
                    "search_checksum": discovery.valid_lan_checksum(sample),
                    "elapsed_ms": delay, **layout(data)}
    return {"result": "no_reply", "search": search_route}


def run(device):
    if (sys.platform != "linux" or not 24 <= device.network.prefixlen <= 30
            or device.ip in (device.network.network_address, device.network.broadcast_address)
            or not any(device.network.subnet_of(ipaddress.IPv4Network(cidr))
                       for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))):
        raise ValueError("private LAN required")
    peer = (str(device.ip), PORT)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(peer)
        local = probe.getsockname()[0]
    if ipaddress.IPv4Address(local) not in device.network or local == peer[0]:
        raise ValueError("unexpected network")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP, PKTINFO, 1)
        sock.bind(("0.0.0.0", PORT))
        return measure(sock, peer, local, device.network)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ps5", type=ipaddress.IPv4Interface, required=True)
    try:
        print(json.dumps(run(parser.parse_args().ps5)))
    except (ValueError, EOFError, OSError):
        sys.exit("Controle indisponible ou reponse non reconnue.")
