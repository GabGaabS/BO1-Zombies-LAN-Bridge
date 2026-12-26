"""Compare T5's two discovery requests from a second Linux LAN peer."""

import argparse
import ipaddress
import re
import socket
import time


PORT = 28964
OOB = b"\xff" * 4
REQUESTS = (b"getinfo xxx", b"2getinfo xxx")
CONTROL = (b"connectReq", b"2getinfo xxx")
PKTINFO = getattr(socket, "IP_PKTINFO", 8)  # Linux


def describe(data):
    if len(data) <= 1024 and data.startswith(OOB + b"connectRes "):
        if re.match(rb'connectRes "mods/t5zr_party" "Kino-[a-f0-9]{8}" "frontend" "zom"(?:\s|\x00|$)', data[4:]):
            return "connectRes kino_frontend"
        return "connectRes other_profile"
    head, sep, body = data.partition(b"\n")
    if head != OOB + b"infoResponse" or not sep or len(data) > 1024:
        return "other"
    parts = body.partition(b"\n")[0].removesuffix(b"\x00").removeprefix(b"\\").split(b"\\")
    keys = [key.lower() for key in parts[::2]]
    if (len(parts) % 2 or not 2 <= len(parts) <= 64 or len(set(keys)) != len(keys)
            or any(not re.fullmatch(rb"[a-z_][a-z0-9_]{0,30}", k) for k in keys)):
        return "infoResponse unparsed"
    populated = {key for key, val in zip(keys, parts[1::2]) if val}
    checks = (b"protocol", b"mapname", b"clients", b"com_maxclients",
              b"hostaddr", b"secid", b"seckey")
    return "infoResponse " + " ".join(k.decode() + ("+" if k in populated else "-") for k in checks)


def destination(ancillary, local):
    for level, kind, value in ancillary:
        if level == socket.IPPROTO_IP and kind == PKTINFO and len(value) == 12:
            target = ipaddress.IPv4Address(value[8:12])
            if target == local:
                return "unicast"
            if target in (ipaddress.IPv4Network((local, 24), strict=False).broadcast_address,
                          ipaddress.IPv4Address("255.255.255.255")):
                return "broadcast"
    return "unknown"


def ask(sock, peer, local, request):
    start = time.monotonic()
    sock.sendto(OOB + request, peer)
    while (left := start + 2 - time.monotonic()) > 0:
        sock.settimeout(left)
        try:
            data, control, flags, source = sock.recvmsg(1025, socket.CMSG_SPACE(12))
        except socket.timeout:
            break
        if source == peer and not flags & socket.MSG_TRUNC:
            return destination(control, local) + " " + describe(data)
    return "timeout"


def compare(host, *, control=False, party_only=False):
    if control and party_only:
        raise ValueError
    ip = ipaddress.IPv4Address(host)
    lan = ipaddress.IPv4Network((ip, 24), strict=False)
    if (not any(lan.subnet_of(ipaddress.IPv4Network(net)) for net in
                ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
            or ip in (lan.network_address, lan.broadcast_address)):
        raise ValueError
    peer = str(ip), PORT
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(peer)
        local = ipaddress.IPv4Address(route.getsockname()[0])
        if local not in lan or local in (ip, lan.network_address, lan.broadcast_address):
            raise ValueError
    # A connected UDP socket would discard replies sent to a broadcast address.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP, PKTINFO, 1)
        sock.bind(("0.0.0.0", PORT))
        requests = CONTROL if control else REQUESTS
        for request in requests[1:] if party_only else requests:
            result = ask(sock, peer, local, request)
            print(request.split()[0].decode(), result, flush=True)
            if request == b"connectReq" and result != "unicast connectRes kino_frontend":
                break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compare", action="store_true",
                      help="Two unicast queries. The game may broadcast its own lobby on the LAN.")
    mode.add_argument("--control", action="store_true",
                      help="Ask for settings first. Only query LAN discovery if Kino answers.")
    mode.add_argument("--party-only", action="store_true",
                      help="One party discovery request for an isolated counter measurement.")
    args = parser.parse_args()
    try:
        compare(args.host, control=args.control, party_only=args.party_only)
    except (ValueError, OSError):
        parser.exit(1, "Check the LAN /24 and availability of Linux UDP 28964.\n")
