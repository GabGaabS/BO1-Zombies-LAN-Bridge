#!/usr/bin/env python3
"""Compare the local dedicated Kino server with the measured PS5 discovery reply."""

import argparse
from collections import Counter
import ipaddress
import json
from pathlib import Path
import re
import socket
import sys
import time

if __package__:
    from . import compat, discovery, framed, lobby
else:
    import compat
    import discovery
    import framed
    import lobby


SERVER = lobby.SERVER
QUERY = discovery.T5_QUERY
# Only this diagnostic server, empty or with the local player, may participate.
PUBLIC_KINO = {
    b"hostname": b"T5ZR-local-test", b"mapname": b"zombie_theater",
    b"gametype": b"zom", b"game": b"", b"pswrd": b"0", b"clients": b"0",
    b"com_maxclients": b"4", b"voice": b"1", b"pure": b"0",
}


def is_test_host(fields):
    return fields == PUBLIC_KINO or fields == {**PUBLIC_KINO, b"clients": b"1"}


def fetch(query=QUERY):
    if query != QUERY:
        raise ValueError("unexpected T5 discovery query")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream:
        upstream.settimeout(discovery.WINDOW_SECONDS)
        upstream.connect(SERVER)
        upstream.send(query)
        return upstream.recv(65535)


def wait_for_player(data):
    """Wait for an actual local T5 client before accepting any LAN request."""
    print("T5 sur ce PC : connect 127.0.0.1:28963 (90 s).", file=sys.stderr, flush=True)
    deadline = time.monotonic() + 90
    while True:
        fields = parse_t5(data)
        if not is_test_host(fields):
            raise ValueError("unexpected test server")
        if fields[b"clients"] == b"1":
            return data
        if time.monotonic() >= deadline:
            raise TimeoutError("no local client")
        time.sleep(2)
        data = fetch()


def parse_t5(data):
    fields = discovery.fields(data, framed=False)
    if fields.get(b"mapname") != b"zombie_theater" or fields.get(b"gametype") != b"zom":
        raise ValueError("expected Kino Zombies")
    discovery.seats(fields)
    return fields


def log_protocol(path):
    protocol = None
    if path is not None:
        with path.open("rb") as stream:
            for line in stream:
                if not re.match(rb"\s*protocol\s", line):
                    continue
                match = re.fullmatch(rb'\s*protocol\s+"(\d{1,10})"\s*', line)
                if not match:
                    raise ValueError("malformed protocol line")
                version = discovery.number(match[1])
                if protocol is not None and protocol != version:
                    raise ValueError("conflicting protocol lines")
                protocol = version
    return protocol


def compare(data, protocol):
    host = discovery.describe(data, framed=False, log_protocol=protocol)
    version = host["protocol"]
    result = {
        "t5_reply_bytes": len(data),
        "t5_protocol_from_log": protocol,
        "ps5_reference_protocol": discovery.PS5_PROTOCOL,
        "same_protocol_number": version == discovery.PS5_PROTOCOL if version is not None else None,
        "ps5_fields_missing_in_t5": host["missing_ps5_fields"],
        "t5_clients": host["clients"],
        "t5_session_fields": host["session"],
        "compatibility_established": False,
    }
    if protocol == discovery.T5_PROTOCOL and is_test_host(parse_t5(data)):
        listing = public_listing(data, protocol)
        result["public_listing_bytes"] = len(listing)
        result["translated_listing"] = discovery.describe(listing, framed=True)
    return result


def public_listing(data, protocol):
    """Use only the public fields of the actual PC server, in console discovery order."""
    fields = parse_t5(data)
    if not is_test_host(fields) or type(protocol) is not int or protocol != discovery.T5_PROTOCOL:
        raise ValueError("expected the measured T5 Kino profile")
    # Both queries have the same fixed public search label. No console identity,
    # platform code, session material or guessed trailer is added.
    parts = [b"challenge", discovery.SEARCH_LABEL, b"protocol", str(protocol).encode("ascii")]
    for key in discovery.SHARED:
        parts.extend((key, fields[key]))
    return discovery.FRAMED_INFO_RESPONSE + b"\\".join(parts)


def discovery_listing(data, protocol, *, console_discovery=False, checksum=True):
    """Translate discovery only. The server and game transport keep their T5 version."""
    listing = public_listing(data, protocol)
    if console_discovery:
        prefix = discovery.FRAMED_INFO_RESPONSE + b"challenge\\" + discovery.SEARCH_LABEL + b"\\protocol\\"
        host_version = prefix + str(protocol).encode("ascii") + b"\\"
        if not listing.startswith(host_version):
            raise ValueError("unexpected discovery fields")
        listing = (prefix + str(discovery.PS5_PROTOCOL).encode("ascii") + b"\\" +
                   listing[len(host_version):])
    return listing + discovery.lan_checksum(listing[2:]) if checksum else listing


def listing_variants(data, protocol):
    """Cross two observed envelopes with the public PC and translated field sets."""
    public = public_listing(data, protocol)
    original = data[len(discovery.INFO_RESPONSE):]
    adapted = public[len(discovery.FRAMED_INFO_RESPONSE):]
    fields = parse_t5(data)
    extra = b"".join(b"\\" + key + b"\\" + fields[key]
                     for key in PUBLIC_KINO if key not in discovery.SHARED)
    return {
        "framed_public": public,
        "direct_public": discovery.INFO_RESPONSE + adapted,
        "direct_t5": data,
        "framed_t5": discovery.FRAMED_INFO_RESPONSE + original,
        "framed_full": public + extra,
    }


def observe_followup(lan, target):
    """Count messages on the already bound socket. Never forward a second packet."""
    counts = Counter()
    deadline = time.monotonic() + discovery.WINDOW_SECONDS
    for _ in range(32):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        lan.settimeout(remaining)
        try:
            data, source = lan.recvfrom(65535)
        except socket.timeout:
            break
        except OSError:
            return {"counts": dict(counts), "stop_reason": "network_error"}
        if time.monotonic() >= deadline:
            break
        if source == target:
            counts[discovery.followup_kind(data)] += 1
    else:
        return {"counts": dict(counts), "stop_reason": "packet_limit"}
    return {"counts": dict(counts), "stop_reason": "duration"}


def check_route(device):
    if device.ip.is_loopback:
        raise ValueError("expected the test server and a private LAN console")
    target = (str(device.ip), framed.PORT)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(target)  # Check the outbound interface without sending a datagram.
        local = ipaddress.IPv4Address(route.getsockname()[0])
        if local not in device.network or local == device.ip:
            raise ValueError("the console must be on the PC's subnet")
    return target


def run_window(device, reference, protocol, *, variant="framed_public"):
    """Local T5 control on an empty server or one selected LAN device at 1/4."""
    listing = listing_variants(reference, protocol).get(variant)
    if listing is None:
        raise ValueError("unknown listing variant")
    expected = b"0" if device is None else b"1"
    if parse_t5(reference)[b"clients"] != expected:
        raise ValueError("unexpected player count before the lobby test")
    if device is not None:
        check_route(device)
    result = lobby.run(reference, listing if device is not None else None, device)
    # A reply alone says nothing about admission. Check the original host
    # through a separate socket while it is still running.
    if result["phase"] == "transport":
        result["clients_at_end"] = None
        try:
            final = parse_t5(fetch())
            if final == {**PUBLIC_KINO, b"clients": final[b"clients"]}:
                result["clients_at_end"] = int(final[b"clients"])
        except (ValueError, OSError):
            pass
    return result


def send_once(device, reference, protocol, *, followup=False):
    """Translate one new query and one listing. Never accept or relay joins."""
    public_listing(reference, protocol)  # Reject unexpected fields before opening the LAN socket.
    target = check_route(device)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as lan:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            lan.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        lan.bind(("0.0.0.0", framed.PORT))
        print("Ouvrir la recherche LAN maintenant (60 s).", file=sys.stderr, flush=True)
        deadline = time.monotonic() + 60
        while (remaining := deadline - time.monotonic()) > 0:
            lan.settimeout(remaining)
            try:
                query, source = lan.recvfrom(65535)
            except socket.timeout:
                break
            if source != target:
                continue
            upstream_query = discovery.t5_query(query)
            if upstream_query is None:
                return {"stage": "unexpected_query", "sent": 0}
            received = time.monotonic()
            if received >= deadline:
                return {"stage": "expired_query", "sent": 0}
            expires = min(deadline, received + discovery.WINDOW_SECONDS)
            try:
                live = fetch(upstream_query)
            except socket.timeout:
                return {"stage": "upstream_timeout", "sent": 0}
            if time.monotonic() >= expires:
                return {"stage": "expired_query", "sent": 0}
            if live != reference:
                return {"stage": "server_changed", "sent": 0}
            listing = public_listing(live, protocol)
            lan.sendto(listing, target)
            result = {"stage": "public_listing_sent", "sent": 1, "bytes": len(listing)}
            if followup:
                result["followup"] = observe_followup(lan, target)
            return result
    return {"stage": "no_query", "sent": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-log", type=Path, help="console.log of this dedicated test server")
    parser.add_argument("--wait-for-player", action="store_true", help="wait for a local T5 player")
    parser.add_argument("--ps5", metavar="IP/PREFIX")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--send-once", action="store_true", help="return one public listing to this console")
    modes.add_argument("--lobby-window", action="store_true",
                       help="hold Kino at 1/4 for discovery and a possible direct T5 request (120 s)")
    modes.add_argument("--local-join-control", action="store_true",
                       help="route the local T5 client's connection through loopback only (120 s)")
    parser.add_argument("--observe-followup", action="store_true",
                        help="count messages from this console for up to 2 s after sending")
    args = parser.parse_args(argv)
    lan = args.send_once or args.lobby_window
    if (args.ps5 is not None) != lan or ((lan or args.local_join_control) and not args.server_log):
        parser.error("supply --server-log for an active test and --ps5 only for a LAN test")
    if args.local_join_control and args.wait_for_player:
        parser.error("--local-join-control requires an empty server")
    if args.observe_followup and not args.send_once:
        parser.error("--observe-followup requires --send-once")
    try:
        device = compat.lan_interface(args.ps5) if lan else None
        data = fetch()
        if args.wait_for_player or args.lobby_window:
            data = wait_for_player(data)
        protocol = log_protocol(args.server_log)
        result = compare(data, protocol)
        if args.lobby_window or args.local_join_control:
            result["trial"] = run_window(device, data, protocol)
        elif device:
            result["trial"] = send_once(device, data, protocol, followup=args.observe_followup)
    except TimeoutError:
        parser.error("timeout waiting for the local server or player")
    except (OSError, ValueError):
        parser.error("check the local test server, Kino reply, log and LAN settings")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
