"""One local, operator-confirmed private lobby check. Run via Test-T5ZRPrivateKino.ps1."""

import argparse
from contextlib import nullcontext
import ipaddress
import json
import os
from pathlib import Path
import select
import socket
import sys
import time

if __package__:
    from . import compat, discovery, kino, lobby, party_events, route_preview
else:
    import compat
    import discovery
    import kino
    import lobby
    import party_events
    import route_preview


def check_players(players):
    if type(players) is not int or not 1 <= players <= 3:
        raise ValueError("confirm a private lobby with at least one free place")


def listing(address, *, direct=False, players=1, native_version=False, lan_host=False):
    # No getinfo reply was observed from the private lobby. Announce only
    # this diagnostic, using the map and headcount confirmed on screen.
    check_players(players)
    if (native_version and not direct) or (lan_host and direct):
        raise ValueError("unexpected discovery profile")
    version = discovery.T5_PROTOCOL if native_version else discovery.PS5_PROTOCOL
    title = b"T5ZR-LAN" if lan_host else b"T5ZR-private"
    parts = (b"challenge", discovery.SEARCH_LABEL, b"protocol", str(version).encode(),
             b"hostname", b"T5ZR-direct" if direct else title, b"mapname", b"zombie_theater",
             b"clients", str(players).encode(), b"com_maxclients", b"4", b"gametype", b"zom")
    return route_preview.with_endpoint(discovery.FRAMED_INFO_RESPONSE + b"\\".join(parts), address)


def verify_client():
    print("CHECK", flush=True)
    if sys.stdin.readline().strip() != "CLIENT_T5_OK":
        raise ValueError("client or port changed")
    return True


def notify_ready():
    # Separate from CHECK. A successful preflight does not mean bind() succeeded.
    print("READY", flush=True)


def read_lan_settings():
    """Ask the isolated T5 client for map settings once. Never send a join."""
    verify_client()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("127.0.0.1", 28964))
        probe.settimeout(discovery.WINDOW_SECONDS)
        notify_ready()
        probe.send(lobby.REQUEST)
        try:
            data = probe.recv(65535)
        except socket.timeout:
            return {"settings": "timeout"}
    return {"settings": lobby.settings_shape(data) or discovery.followup_kind(data), "bytes": len(data)}


def diagnostic(report):
    """Compare the public shape with trial E, without inferring an error or admission."""
    if not report.get("listings"):
        return {"stage": "no_listing"}
    if report.get("session_observed") is False:
        return {"stage": "direct_unobserved"}
    relay = report.get("relay", {})
    if relay.get("stop") == "unexpected_first_reply":
        if relay.get("reply_kind") == "direct_disconnect":
            return {"stage": "host_disconnect"}
        return {"stage": "changed_exchange", "first_difference": 2}
    rows = relay.get("headers", [])
    if not rows:
        if relay.get("to_console") or report.get("native_reply", {}).get("result") == "reply":
            return {"stage": "host_replied"}
        if report.get("association_request"):
            return {"stage": "session_request"}
        if report.get("address_replies"):
            return {"stage": "address_confirmed"}
        if report.get("address_requests"):
            return {"stage": "address_request"}
        return {"stage": "listed"}

    reference = (("to_pc", "0102", 16), ("to_console", "0202", 38),
                 ("to_pc", "0302", 189), ("to_console", "0502", 15))
    for index, row in enumerate(rows):
        expected = reference[index if index < 2 else 2 + index % 2]
        if ((row["direction"], row["header"], row["size"]) != expected or
                (index >= 4 and not row["same_as_previous"])):
            return {"stage": "changed_exchange", "first_difference": index + 1}
    # Extended trials count all traffic but describe only a contiguous prefix.
    # Never infer a missing reply or a persistent loop from that prefix.
    if sum(relay.get("totals", {}).values()) > len(rows):
        return {"stage": "prefix_only", "compared": len(rows)}
    if len(rows) > 1 and rows[-1]["direction"] == "to_pc":
        return {"stage": "unanswered_request", "message": len(rows)}
    pairs = max(0, (len(rows) - 2) // 2)
    if pairs >= 2:
        return {"stage": "repeated_pair", "pairs": pairs}
    return {"stage": "host_replied" if len(rows) >= 2 else "session_request"}


def describe_header(data, direction, elapsed_ms, previous):
    """Keep the public envelope and, on T5 error replies, a fixed status label."""
    header = data[:2].hex() if len(data) >= 2 and 1 <= data[0] <= 6 and data[1] == 2 else "other"
    row = {"direction": direction, "ms": elapsed_ms, "size": len(data),
           "header": header, "same_as_previous": previous == data}
    # T5 sendError / handleError: six header bytes, etype, eight private bytes.
    # Interpret only the named status. Never export the identifier or unknown values.
    if direction == "to_console" and header == "0502" and len(data) == 15:
        row["session_error"] = "bad_security_id" if data[6] == 0 else "unknown"
    return row


def target_port(lan_host, lan_game_port):
    if lan_game_port and not lan_host:
        raise ValueError("game port requires the isolated LAN client")
    if lan_host:
        return 28964 if lan_game_port else 3075
    return 3074


def ssh_endpoints(network, expected_pc):
    """Only the initiating PC and this SSH server can be the two bridge endpoints."""
    parts = os.environ.get("SSH_CONNECTION", "").split()
    if len(parts) != 4 or parts[0] != expected_pc:
        raise ValueError("unconfirmed SSH client")
    pc, bridge = (ipaddress.IPv4Address(parts[i]) for i in (0, 2))
    if (network.is_loopback or not 24 <= network.prefixlen <= 30 or pc == bridge or
            any(ip not in network or ip in (network.network_address, network.broadcast_address)
                for ip in (pc, bridge))):
        raise ValueError("expected two distinct LAN endpoints")
    return str(pc), str(bridge)


def ssh_route(device, expected_pc):
    peers = ssh_endpoints(device.network, expected_pc)
    if str(device.ip) in peers:
        raise ValueError("expected three distinct LAN devices")
    return peers


def relay_session(endpoint, source, first, deadline, *, headers=False, local_interface=False,
                  extended_trial=False, lan_host=False, lan_game_port=False, ssh_device=None,
                  owner_check=None, allow_retries=False, observer_socket=None):
    """Keep one UDP mapping. Forward opaque data only to the two original peers."""
    if allow_retries and (owner_check is None or not headers or extended_trial or ssh_device is not None
                          or local_interface or lan_host):
        raise ValueError("initial retries require the checked local session channel")
    if extended_trial and not (local_interface and headers):
        raise ValueError("extended trial requires the local interface diagnostic")
    if lan_host and not (local_interface and headers and not extended_trial):
        raise ValueError("LAN host requires the short interface diagnostic")
    if ssh_device is not None and (not local_interface or not headers or extended_trial or lan_host):
        raise ValueError("SSH requires the short connected-client trial")
    port = target_port(lan_host, lan_game_port)
    if source[1] != 3074 or not route_preview.is_association_request(first):
        raise ValueError("unexpected first datagram")
    start = time.monotonic()
    end = min(deadline, start + 15)
    stats = {"to_pc": [], "to_console": [], "stop": "limit"}
    previous = {}
    transport = None
    observe_local = owner_check is not None and not local_interface
    if owner_check is not None:
        transport = stats["transport"] = {
            "path": "ssh" if ssh_device else "lan" if local_interface else "loopback",
            "console_received": 1, "host_received": 0,
            "host_other_port": 0, "lan_other_address": 0, "unexpected_client_port": 0,
            "initial_retries": 0, "other_before_reply": 0, "first_reply_rejected": 0,
            "console_duplicates": 0, "host_duplicates": 0,
        }
        # Received and forwarded sequences can differ even for an exact peer.
        last_received = {"console": first}
        if allow_retries:
            transport["forwarded_retries"] = 0
        if observe_local:
            transport.update(other_ports={}, lan_returns={}, loopback_other_address=0)
            lan_address = endpoint.getsockname()[0]

    def count_port(bucket, peer_port):
        counts = transport[bucket]
        # T5's local port search can advance from its starting port up to 99 times.
        key = str(peer_port) if 3074 <= peer_port <= 3173 or peer_port in (28960, 28964) else "other"
        counts[key] = counts.get(key, 0) + 1

    def received(sender, data):
        transport[sender + "_received"] += 1
        if last_received.get(sender) == data:
            transport[sender + "_duplicates"] += 1
        last_received[sender] = data

    if extended_trial:
        stats["totals"] = {"to_pc": 0, "to_console": 0}
        last = {"to_pc": start, "to_console": start}
        next_check = start
        interval, count = 0, 1

    def check_owner():
        before = time.perf_counter()
        (owner_check or verify_client)()
        if headers:
            elapsed = round((time.perf_counter() - before) * 1000)
            stats["peak_check_ms"] = max(elapsed, stats.get("peak_check_ms", 0))

    def record(data, direction, sent_at):
        if extended_trial:
            stats["totals"][direction] += 1
            # Keep a contiguous prefix so the comparison never skips a turn.
            if max(len(stats["to_pc"]), len(stats["to_console"])) >= 12:
                return
        stats[direction].append(len(data))
        if headers:
            elapsed_ms = round((sent_at - start) * 1000)
            if transport is not None and direction == "to_pc":
                timing = stats.setdefault("timing", {"first_send_delay_ms": elapsed_ms, "to_pc_ms": []})
                offset = elapsed_ms - timing["first_send_delay_ms"]
                timing["to_pc_ms"].append(offset)
                timing.update(end_ms=offset, after_last_send_ms=0)
            row = describe_header(data, direction, elapsed_ms, previous.get(direction))
            stats.setdefault("headers", []).append(row)
            previous[direction] = data

    # Alternate path: T5 sees exactly the IPv4 and port advertised by the relay.
    # Never accept a destination from the client or from the discovery payload.
    if local_interface:
        local_ip, local_port = endpoint.getsockname()
        address = ipaddress.IPv4Address(local_ip)
        if (address.is_loopback or not any(address in net for net in compat.relay.LAN_NETWORKS)
                or source[0] == local_ip or local_port in (3074, 3075, 28960, 28964)):
            raise ValueError("expected a separate LAN relay bound on this PC")
        host = (local_ip, port)
        stats["pc_route"] = "bound_interface"
        if ssh_device is not None:
            device, expected_pc = ssh_device
            pc, bridge = ssh_route(device, expected_pc)
            if local_ip != bridge or source[0] != str(device.ip):
                raise ValueError("SSH route changed")
            host = (pc, port)
            stats["pc_route"] = "ssh_peer"

    if observer_socket is not None:
        if (not allow_retries or not observe_local or observer_socket is endpoint or
                observer_socket.family != socket.AF_INET or observer_socket.type != socket.SOCK_DGRAM):
            raise ValueError("observer requires a separate checked loopback socket")
        ip, reserved_port = observer_socket.getsockname()
        if ip != "127.0.0.1" or not 1024 <= reserved_port <= 65535:
            raise ValueError("unusable observer source")
        try:
            observer_socket.getpeername()
        except OSError:
            pass
        else:
            raise ValueError("observer requires unconnected UDP to see other source ports")
        channel = nullcontext(observer_socket)
    else:
        channel = nullcontext(endpoint) if local_interface else socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    with channel as native:
        if local_interface:
            readers = [endpoint]

            def to_host(data):
                endpoint.sendto(data, host)
        elif observe_local:
            # A connected UDP socket hides replies sent from a different port.
            host = ("127.0.0.1", port)
            if observer_socket is None:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    native.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                native.bind(("127.0.0.1", 0))
            readers = [native, endpoint]

            def to_host(data):
                native.sendto(data, host)
        else:
            native.connect(("127.0.0.1", 3074))
            readers = [native, endpoint]
            to_host = native.send
        check_owner()
        if observer_socket is not None and select.select([native], [], [], 0)[0]:
            raise ValueError("reserved socket received data before the first send")
        if time.monotonic() >= end:
            return {**stats, "stop": "expired"}
        to_host(first)
        # Timestamp completed writes in the checked trial. Keep the legacy
        # diagnostic clock on other paths.
        record(first, "to_pc", time.monotonic() if transport is not None else start)
        for _ in range(75000 if extended_trial else 64):
            retry = False
            timeout = end - time.monotonic()
            if timeout <= 0:
                return {**stats, "stop": "duration"}
            ready, _, _ = select.select(readers, [], [], timeout)
            if "timing" in stats:
                # Time spent checking ownership after the last poll cannot
                # establish that no reply was waiting on either socket.
                timing = stats["timing"]
                elapsed_ms = round((min(time.monotonic(), end) - start) * 1000)
                timing["end_ms"] = elapsed_ms - timing["first_send_delay_ms"]
                timing["after_last_send_ms"] = timing["end_ms"] - timing["to_pc_ms"][-1]
            if not ready:
                return {**stats, "stop": "duration"}
            if observe_local and native in ready:
                try:
                    data, peer = native.recvfrom(65535)
                except (ConnectionResetError, ConnectionRefusedError):
                    return {**stats, "stop": "local_udp_error"}
                if peer != host:
                    if peer[0] == host[0]:
                        transport["host_other_port"] += 1
                        count_port("other_ports", peer[1])
                    else:
                        transport["loopback_other_address"] += 1
                    continue
                from_host = True
            elif not local_interface and native in ready:
                data = native.recv(65535)
                from_host = True
            else:
                data, peer = endpoint.recvfrom(65535)
                from_host = local_interface and peer == host
                if not from_host:
                    if peer != source:
                        if transport is not None:
                            if peer[0] == source[0]:
                                transport["unexpected_client_port"] += 1
                            elif local_interface and peer[0] == host[0]:
                                transport["host_other_port"] += 1
                            elif observe_local and peer[0] == lan_address:
                                count_port("lan_returns", peer[1])
                            else:
                                transport["lan_other_address"] += 1
                        continue
                    if transport is not None:
                        received("console", data)
                    # A second address check still targets the relay, not the game.
                    if len(data) == 29 and data.startswith(b"\x0d\x02\x00"):
                        stats["late_address_checks"] = stats.get("late_address_checks", 0) + 1
                        continue
                    if not stats["to_console"]:
                        if transport is not None:
                            transport["initial_retries" if data == first else "other_before_reply"] += 1
                        # Only repeat what this same client actually resent.
                        # Keep the existing mapping. No timers or generated retries.
                        if not allow_retries or data != first or transport["forwarded_retries"] >= 5:
                            continue
                        retry = True
            if transport is not None and from_host:
                received("host", data)
                if not stats["to_console"]:
                    # The first reply can still fail validation or expire before send.
                    transport["first_reply_rejected"] = 1
            direction = "to_console" if from_host else "to_pc"
            if from_host and not stats[direction] and (len(data) != 38 or data[:2] != b"\x02\x02"):
                if headers and transport is not None:
                    # Preserve the first rejection as an observation only. The
                    # forwarded transcript must still reflect what was sent.
                    stats["unforwarded_reply"] = describe_header(
                        data, direction, round((time.monotonic() - start) * 1000), None)
                return {**stats, "stop": "unexpected_first_reply", "size": len(data),
                        "reply_kind": discovery.followup_kind(data)}
            if not extended_trial and len(stats[direction]) >= 12:
                break
            if not 1 <= len(data) <= 1400:
                return {**stats, "stop": "size_limit"}
            if data.startswith(b"\xff" * 4) or data[2:6] == b"\xff" * 4:
                return {**stats, "stop": "out_of_band"}
            check_due = not extended_trial or time.monotonic() >= next_check
            if check_due:
                check_owner()
            now = time.monotonic()
            if now >= end:
                return {**stats, "stop": "duration"}
            if extended_trial:
                if check_due:
                    next_check = now + 1
                if int(now - start) != interval:
                    interval, count = int(now - start), 0
                count += 1
                if count > 250:
                    return {**stats, "stop": "rate_limit"}
                last[direction] = now
                end = min(start + 300, min(last.values()) + 15)
            if from_host:
                endpoint.sendto(data, source)
                if transport is not None:
                    transport["first_reply_rejected"] = 0
            else:
                to_host(data)
                if retry:
                    transport["forwarded_retries"] += 1
            record(data, direction, time.monotonic() if transport is not None else now)
    return stats


def direct_listing(device, peer, *, players=1, native_version=False, expected_local=None):
    """Only reply to discovery. Session traffic goes straight to the client."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(peer)
        local = probe.getsockname()[0]
    if expected_local is not None and local != expected_local:
        raise ValueError("the outgoing interface changed")
    data = listing((local, 3074), direct=True, players=players, native_version=native_version)
    target = (str(device.network.broadcast_address), peer[1])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as lan:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            lan.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        lan.bind(("0.0.0.0", peer[1]))
        lan.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        row = dict(route_preview._counters(data, 100, True), session_observed=False)
        notify_ready()
        row["stop"] = route_preview._listen(lan, peer, target, True, data, row, window=40,
                                            host_check=verify_client)
    return row


def run(device, *, relay=False, direct=False, headers=False, players=1, native_version=False,
        expected_local=None, local_interface=False, extended_trial=False, log=None, lan_host=False,
        lan_game_port=False, ssh_host=False):
    check_players(players)
    port = target_port(lan_host, lan_game_port)
    if lan_host and (not local_interface or extended_trial or players != 1):
        raise ValueError("LAN host requires the short single-player lobby diagnostic")
    if (direct and relay) or (headers and not relay) or (native_version and not direct) or (
            local_interface and not (relay and headers and expected_local)) or (extended_trial and not local_interface):
        raise ValueError("choose a single route")
    device = compat.lan_interface(str(device))
    if device.ip.is_loopback or not 24 <= device.network.prefixlen <= 30:
        raise ValueError("private console required")
    ssh_device = None
    if ssh_host:
        if not local_interface or extended_trial or lan_host or players != 1 or log is not None:
            raise ValueError("SSH requires a single connected player and no remote logs")
        ssh_device = (device, expected_local)
        _, expected_local = ssh_route(*ssh_device)
    verify_client()
    peer = kino.check_route(device)
    if log is not None:
        start = party_events.begin(log)
    session_start = None

    def forward(endpoint, source, first, deadline):
        nonlocal session_start
        if log is not None:
            session_start = party_events.begin(log)
        return relay_session(endpoint, source, first, deadline, headers=headers,
                             local_interface=local_interface, extended_trial=extended_trial, lan_host=lan_host,
                             lan_game_port=lan_game_port, ssh_device=ssh_device)

    if direct:
        mode = "direct"
        result = direct_listing(device, peer, players=players, native_version=native_version,
                                expected_local=expected_local)
    else:
        mode = "relay" if relay else "probe"
        if local_interface:
            mode = "extended_trial" if extended_trial else "interface_relay"
        if ssh_host:
            mode = "ssh_relay"
        result = route_preview.diagnostic_window(
            device, peer, discovery.T5_PROTOCOL, True, True, port,
            verify_client, "127.0.0.1", players, lambda address: listing(address, players=players, lan_host=lan_host),
            private_relay=forward if relay else None, on_ready=notify_ready, expected_local=expected_local)
        if lan_host:
            result["lan_target"] = "game" if lan_game_port else "session"
    result.update(host="lan_lobby" if lan_host else "private_lobby", source="operator_confirmed", clients=players,
                  server_protocol=discovery.T5_PROTOCOL, compatibility_established=False,
                  discovery_protocol=discovery.T5_PROTOCOL if native_version else discovery.PS5_PROTOCOL,
                  mode=mode, diagnostic=diagnostic(result))
    if log is not None:
        if session_start is not None:
            result["before_session"] = party_events.finish(log, start, end=session_start)
            result["client_log"] = party_events.finish(log, session_start)
        elif "relay" in result:
            result["client_log"] = {"coverage": "unavailable"}
        else:
            result["client_log"] = party_events.finish(log, start)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--ps5", type=compat.lan_interface)
    target.add_argument("--read-lan-settings", action="store_true")
    parser.add_argument("--local")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--relay-session", action="store_true")
    mode.add_argument("--direct", action="store_true")
    parser.add_argument("--players", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--native-version", action="store_true")
    parser.add_argument("--local-interface", action="store_true")
    parser.add_argument("--extended-trial", action="store_true")
    parser.add_argument("--lan-log", type=Path)
    parser.add_argument("--lan-game-port", action="store_true")
    parser.add_argument("--ssh-host", action="store_true")
    parser.add_argument("--headers", action="store_true")
    args = parser.parse_args()
    try:
        if sys.stdin.isatty():
            raise ValueError("start from the private lobby launcher")
        if args.read_lan_settings:
            if len(sys.argv) != 2:
                parser.error("the local settings check runs alone")
            print(json.dumps(read_lan_settings()))
            sys.exit(0)
        if not args.local:
            parser.error("--local is required for a console trial")
        if args.lan_log:
            log = args.lan_log
        elif not args.ssh_host and (args.headers or args.direct) and "LOCALAPPDATA" in os.environ:
            log = Path(os.environ["LOCALAPPDATA"]) / "Plutonium/storage/t5/main/console.log"
        else:
            log = None
        report = run(args.ps5, relay=args.relay_session, direct=args.direct, headers=args.headers,
                     players=args.players, native_version=args.native_version, expected_local=args.local,
                     local_interface=args.local_interface, extended_trial=args.extended_trial, log=log,
                     lan_host=args.lan_log is not None, lan_game_port=args.lan_game_port, ssh_host=args.ssh_host)
        print(json.dumps(report))
    except (ValueError, EOFError, OSError):
        sys.exit("Contrôle du salon privé indisponible.")
