"""Test Kino discovery, then optionally a bounded T5 join or the LAN address path."""

import argparse
import base64
import ipaddress
import json
from pathlib import Path
import re
import select
import socket
import sys
import time

if __package__:
    from . import compat, discovery, framed, kino, lobby
else:
    import compat
    import discovery
    import framed
    import kino
    import lobby


def _counters(listing, delay_ms, checksum):
    return {
        "delay_ms": delay_ms, "bytes": len(listing), "first_search_ms": None,
        "searches": 0, "listings": 0, "coalesced_searches": 0, "limited_searches": 0,
        "checksum": checksum, "invalid_search_checksum": 0, "same_ip_other_port": 0,
        "other_client_messages": 0, "request_during_preview": 0,
        "reply_ms": [], "last_search_to_send_ms": [],
    }


def preview(device, log, *, broadcast=False, delay_ms=0, console_discovery=False, checksum=False):
    """Wait for one console on UDP 17476. A broadcast is visible to the entire LAN."""
    if type(broadcast) is not bool or type(delay_ms) is not int or delay_ms not in (0, 100):
        raise ValueError("expected an explicit route and a delay of 0 or 100 ms")
    if type(console_discovery) is not bool or type(checksum) is not bool:
        raise ValueError("expected an explicit discovery profile")
    device = compat.lan_interface(str(device))
    if device.ip.is_loopback or (broadcast and not 24 <= device.network.prefixlen <= 30):
        raise ValueError("expected a LAN peer, /24 to /30 for directed broadcast")
    protocol = kino.log_protocol(log)
    if protocol != discovery.T5_PROTOCOL:
        raise ValueError("unexpected T5 protocol")
    peer = kino.check_route(device)
    reference = kino.fetch()
    if kino.parse_t5(reference) != {**kino.PUBLIC_KINO, b"clients": b"1"}:
        raise ValueError("expected the occupied Kino test server")
    listing = kino.discovery_listing(reference, protocol, console_discovery=console_discovery, checksum=checksum)
    destination = (str(device.network.broadcast_address), framed.PORT) if broadcast else peer
    report = {
        **_counters(listing, delay_ms, checksum),
        "route": "directed_broadcast" if broadcast else "unicast",
        "server_protocol": protocol,
        "discovery_protocol": discovery.PS5_PROTOCOL if console_discovery else protocol,
    }
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as lan:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            lan.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        lan.bind(("0.0.0.0", framed.PORT))
        if broadcast:
            lan.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        mode = "diffusion sur le LAN" if broadcast else "réponse directe"
        print(f"Ouvre la liste LAN sans rejoindre ({mode}, {delay_ms} ms). "
              "45 s pour ouvrir, puis 15 s dès la première recherche.", file=sys.stderr, flush=True)
        try:
            report["stop"] = _listen(lan, peer, destination, reference, listing, report)
        except OSError:
            report["stop"] = "network_error"
    return report


def _listen(lan, peer, destination, reference, listing, report, *, window=lobby.PREVIEW_SECONDS,
            endpoint=None, acknowledge=False, session_port=None, host_check=None, session_host="127.0.0.1",
            private_relay=None):
    fetch = host_check if host_check is not None else kino.fetch
    started = time.monotonic()
    deadline = started + (90 if session_port and endpoint is not None and
                          session_host == "127.0.0.1" else lobby.SEARCH_WAIT_SECONDS)
    next_allowed = started
    pending = None
    last_search = None
    last_ack = None
    delay = report["delay_ms"] / 1000
    # Bound incoming traffic too, including unrelated packets on this socket.
    for _ in range(512):
        now = time.monotonic()
        if now >= deadline:
            return "duration" if report["searches"] else "no_query"
        wake = deadline
        if pending is not None:
            wake = min(deadline, pending + delay)
            if now >= wake:
                # Revalidate occupancy after the wait, immediately before sending.
                try:
                    live = fetch()
                except socket.timeout:
                    return "upstream_timeout"
                if live != reference:
                    return "host_changed"
                sent = time.monotonic()
                if sent >= min(deadline, pending + discovery.WINDOW_SECONDS):
                    return "expired_query"
                if lan.sendto(listing, destination) != len(listing):
                    return "network_error"
                report["listings"] += 1
                report["reply_ms"].append(round((sent - pending) * 1000))
                report["last_search_to_send_ms"].append(round((sent - last_search) * 1000))
                next_allowed = time.monotonic() + 1
                pending = None
                continue
        if endpoint is not None:
            ready, _, _ = select.select([lan, endpoint], [], [], wake - now)
            if not ready:
                continue
            if endpoint in ready:
                packet, addr = endpoint.recvfrom(65535)
                now = time.monotonic()
                if now >= deadline or not report["listings"] or addr[0] != peer[0]:
                    continue
                if not report["endpoint_packets"]:
                    report["first_size"] = len(packet)
                    report["from_game_port"] = addr[1] == 3074
                report["endpoint_packets"] += 1
                if packet[:3] == b"\x0d\x02\x00" and len(packet) == 29:
                    report["address_requests"] += 1
                    reply = address_reply(packet, addr, endpoint.getsockname(), peer[0])
                    if reply is None:
                        report["address_mismatch"] += 1
                    elif (acknowledge and report["address_replies"] < 6
                          and (last_ack is None or now - last_ack >= 0.5)):
                        if fetch() != reference:
                            return "host_changed"
                        if time.monotonic() >= min(deadline, now + 2):
                            return "expired_query"
                        endpoint.sendto(reply, addr)
                        report["address_replies"] += 1
                        last_ack = time.monotonic()
                elif last_ack is not None and addr[1] == 3074:
                    report["after_reply"] += 1
                    if report["after_reply"] == 1:
                        report["next_size"] = len(packet)
                        print("Message suivant reçu.", file=sys.stderr, flush=True)
                    elif not session_port or report["association_request"]:
                        continue
                    # Preserve the first observation, but only a valid request consumes the probe.
                    report["association_request"] = is_association_request(packet)
                    if not session_port:
                        continue
                    if not report["association_request"]:
                        report["ignored_before_association"] = report["after_reply"]
                        continue
                    if fetch() != reference:
                        return "host_changed"
                    if time.monotonic() >= min(deadline, now + 2):
                        return "expired_query"
                    if private_relay is not None:
                        report["relay"] = private_relay(endpoint, addr, packet, deadline)
                        return "private_relay_finished"
                    if session_host == "127.0.0.1":
                        report["native_reply"] = session_check(packet, session_port)
                    else:
                        report["native_reply"] = session_check(packet, session_port, host=session_host)
                continue
        lan.settimeout(wake - now)
        try:
            data, source = lan.recvfrom(65535)
        except socket.timeout:
            continue
        received = time.monotonic()
        if received >= deadline or source[0] != peer[0]:
            continue
        if source != peer:
            report["same_ip_other_port"] += 1
        elif data == lobby.REQUEST:
            report["request_during_preview"] += 1
        elif discovery.t5_query(data) is None:
            report["other_client_messages"] += 1
        elif report["checksum"] and not discovery.valid_lan_checksum(data):
            report["invalid_search_checksum"] += 1
        else:
            if not report["searches"]:
                deadline = received + window
                report["first_search_ms"] = round((received - started) * 1000)
            report["searches"] += 1
            last_search = received
            if pending is not None:
                # Duplicates never postpone the reply or extend the preview.
                report["coalesced_searches"] += 1
            elif (received < next_allowed or received + delay >= deadline
                  or report["listings"] >= lobby.PREVIEW_LIMIT):
                report["limited_searches"] += 1
            else:
                pending = received
    return "packet_limit"


def join(device, log):
    """Only the measured direct T5 request can open transport after a fresh listing."""
    device = compat.lan_interface(str(device))
    kino.check_route(device)
    protocol = kino.log_protocol(log)
    reference = kino.fetch()
    listing = kino.discovery_listing(reference, protocol, console_discovery=True)
    return lobby.run(reference, listing, device, public_broadcast=True)


def endpoint_listing(reference, protocol, address):
    base = kino.discovery_listing(reference, protocol, console_discovery=True, checksum=False)
    return with_endpoint(base, address)


def with_endpoint(base, address):
    """BO2-inspired address layout. Only the local diagnostic socket is advertised."""
    ip, port = address
    own = ipaddress.IPv4Address(ip)
    if not any(own in net for net in compat.relay.LAN_NETWORKS) or own.is_loopback or not 1024 <= port <= 65535:
        raise ValueError("private endpoint required")
    endpoint = own.packed + port.to_bytes(2, "little")
    address_bytes = endpoint + b"\x00\xff\x00\xff\x00\x00" * 4 + endpoint + b"\x01"
    body = base + b"\\hostaddr\\" + base64.b64encode(address_bytes)
    return body + discovery.lan_checksum(body[2:])


def address_reply(packet, source, local, console):
    """Reply to an address check for this exact socket. No other destinations."""
    if source != (console, 3074) or len(packet) != 29 or packet[:3] != b"\x0d\x02\x00":
        return None
    pair = b"".join(socket.inet_aton(ip) + port.to_bytes(2, "little") for ip, port in (source, local))
    if packet[17:] != pair:
        return None
    return b"\x0c" + packet[1:]


def is_association_request(packet):
    return len(packet) == 16 and packet.startswith(b"\x01\x02") and packet[2:6] != b"\xff" * 4


def session_check(packet, port, *, host="127.0.0.1"):
    """Single opaque association request to the dedicated host. Return no response content."""
    if port not in (3074, 3075) or not is_association_request(packet):
        raise ValueError("unexpected association request")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as native:
        native.settimeout(2)
        ip = ipaddress.IPv4Address(host)
        if host != "127.0.0.1" and (ip.is_loopback or not any(ip in n for n in compat.relay.LAN_NETWORKS)):
            raise ValueError("private address required")
        native.connect((host, port))
        native.send(packet)
        try:
            data = native.recv(65535)
        except socket.timeout:
            return {"result": "timeout"}
        except OSError:
            return {"result": "network_error"}
        return {"result": "reply", "size": len(data)}


def verify_session_port(log, port):
    """Require a single DW port in the fresh dedicated server log."""
    with log.open("rb") as stream:
        bound = {int(match[1]) for line in stream
                 if (match := re.fullmatch(rb"\s*Bound DW port to (\d{1,5})\s*", line))}
    if port not in (3074, 3075) or bound != {port}:
        raise ValueError("unconfirmed DW port")


def endpoint_control(device, log, *, acknowledge=False, session_port=None, active_round=False,
                     waiting_player=False):
    """Count arrivals on our temporary LAN socket without saving session data."""
    with_player = active_round or waiting_player
    if (active_round and waiting_player) or (with_player and not session_port):
        raise ValueError("choose a single dedicated session check")
    device = compat.lan_interface(str(device))
    if not 24 <= device.network.prefixlen <= 30:
        raise ValueError("expected /24 to /30")
    peer = kino.check_route(device)
    protocol = kino.log_protocol(log)
    reference = kino.fetch()
    if session_port is not None:
        if not acknowledge:
            raise ValueError("expected an address check before the session probe")
        verify_session_port(log, session_port)
    if with_player:
        if kino.parse_t5(reference) != kino.PUBLIC_KINO:
            raise ValueError("expected fresh empty test server")
        reference = kino.wait_for_player(reference)
        state = "peut bouger pendant la manche" if active_round else "voit Kino en attente de joueurs avant la manche"
        print(f"Si le joueur PC {state}, saisir o pour lancer la recherche. Sinon, saisir n.", flush=True)
        if input().strip().lower() != "o" or kino.fetch() != reference:
            return {"stop": "cancelled_or_changed", "listings": 0}
    expected = b"0" if session_port and not with_player else b"1"
    if kino.parse_t5(reference) != {**kino.PUBLIC_KINO, b"clients": expected}:
        raise ValueError("unexpected player count")
    result = endpoint_window(device, peer, protocol, reference, acknowledge, session_port)
    if with_player:
        result["pc_state_at_confirmation"] = "active" if active_round else "waiting"
    return result


def endpoint_window(device, peer, protocol, reference, acknowledge, session_port, *,
                    host_check=None, session_host="127.0.0.1"):
    expected = kino.parse_t5(reference)[b"clients"]
    return diagnostic_window(device, peer, protocol, reference, acknowledge, session_port,
                             host_check, session_host, int(expected),
                             lambda address: endpoint_listing(reference, protocol, address))


def diagnostic_window(device, peer, protocol, reference, acknowledge, session_port,
                      host_check, session_host, clients, make_listing, *, private_relay=None,
                      on_ready=None, expected_local=None):
    """Keep the sockets, counters and limits identical for both types of PC host."""
    if private_relay is not None and (session_host != "127.0.0.1" or
                                      not (session_port == 3074 or
                                           (session_port in (3075, 28964) and expected_local and clients == 1)) or
                                      host_check is None or not acknowledge or
                                      type(clients) is not int or not 1 <= clients <= 3):
        raise ValueError("private client required")
    if session_host != "127.0.0.1":
        ip = ipaddress.IPv4Address(session_host)
        if (host_check is None or ip not in device.network or clients != 0 or
                ip in (device.ip, device.network.broadcast_address, device.network.network_address)):
            raise ValueError("unexpected target")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(peer)
        local = probe.getsockname()[0]
    if (ipaddress.IPv4Address(local) not in device.network or local in (peer[0], session_host)
            or (expected_local is not None and local != expected_local)):
        raise ValueError("unexpected network")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as lan, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as endpoint:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            for sock in (lan, endpoint):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        lan.bind(("0.0.0.0", framed.PORT))
        endpoint.bind((local, 0))
        listing = make_listing(endpoint.getsockname())
        lan.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        target = (str(device.network.broadcast_address), framed.PORT)
        report = {**_counters(listing, 100, True), "clients": clients,
                  "server_protocol": protocol, "discovery_protocol": discovery.PS5_PROTOCOL,
                  "compatibility_established": False, "endpoint_packets": 0,
                  "address_requests": 0, "address_replies": 0, "address_mismatch": 0, "after_reply": 0}
        if on_ready is not None:
            on_ready()
        else:
            print("Ouvrir la liste et choisir Kino au signal.", file=sys.stderr, flush=True)
        report["stop"] = _listen(lan, peer, target, reference, listing, report, window=40,
                                 endpoint=endpoint, acknowledge=acknowledge, session_port=session_port,
                                 host_check=host_check, session_host=session_host, private_relay=private_relay)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ps5", required=True, type=compat.lan_interface)
    parser.add_argument("--server-log", required=True, type=Path)
    parser.add_argument("--broadcast", action="store_true", help="Send public Kino listings to the whole LAN")
    parser.add_argument("--delay-ms", type=int, choices=(0, 100), default=0)
    parser.add_argument("--checksum", action="store_true", help="Verify queries and append BO1 LAN checksum")
    parser.add_argument("--join", action="store_true", help="Attempt entry after a fresh checked LAN listing")
    parser.add_argument("--endpoint", action="store_true", help="Advertise a private LAN socket, receive-only by default")
    parser.add_argument("--ack-address", action="store_true", help="Acknowledge this socket's LAN address only")
    parser.add_argument("--server-session-port", type=int, choices=(3074, 3075), help=argparse.SUPPRESS)
    state = parser.add_mutually_exclusive_group()
    state.add_argument("--active-round", action="store_true", help="Wait for confirmation of an actual round")
    state.add_argument("--waiting-player", action="store_true", help="Confirm the PC is waiting before the round")
    parser.add_argument("--console-discovery", action="store_true",
                        help="Preview the 3145 discovery format only. Never accept connections.")
    args = parser.parse_args()
    try:
        if (args.active_round or args.waiting_player) and not args.server_session_port:
            parser.error("use the dedicated session check launcher")
        if args.server_session_port and not args.ack_address:
            parser.error("use the dedicated session check launcher")
        if args.ack_address and not args.endpoint:
            parser.error("--ack-address requires --endpoint")
        if args.endpoint:
            if args.join or not args.broadcast or args.delay_ms != 100 or not args.checksum or not args.console_discovery:
                parser.error("--endpoint requires --broadcast --console-discovery --checksum --delay-ms 100 without --join")
            result = endpoint_control(args.ps5, args.server_log, acknowledge=args.ack_address,
                                      session_port=args.server_session_port, active_round=args.active_round,
                                      waiting_player=args.waiting_player)
        elif args.join:
            if not (args.broadcast and args.console_discovery and args.checksum and args.delay_ms == 100):
                parser.error("--join requires --broadcast --console-discovery --checksum --delay-ms 100")
            result = join(args.ps5, args.server_log)
        else:
            result = preview(args.ps5, args.server_log, broadcast=args.broadcast, delay_ms=args.delay_ms,
                             console_discovery=args.console_discovery, checksum=args.checksum)
    except (ValueError, OSError):
        sys.exit("Vérifier le serveur de test Kino, son occupation et le réseau local.")
    print(json.dumps(result))
