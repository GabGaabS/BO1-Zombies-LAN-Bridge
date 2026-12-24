#!/usr/bin/env python3
"""BO1 Zombies LAN discovery and transport checks for a native PS5 and a T5 PC.

Only 'bridge' opens sockets. No command, player identity or session is generated.
"""

import argparse
from collections import Counter
import ipaddress
import json
from pathlib import Path
import sys

if __package__:
    from . import analyze, relay
else:
    import analyze
    import relay


# Candidate plaintext discovery messages. No assumption that either build
# actually uses them. Never treat arbitrary binary broadcasts as game traffic.
QUERIES = analyze.DISCOVERY_RESPONSES
LIMIT = "UDP observations only. Lobby entry, map loading and synchronized play require in-game checks."


def lan_interface(value):
    if "/" not in value:
        raise ValueError("use the device IPv4 and actual subnet prefix, e.g. 192.168.1.10/24")
    device = ipaddress.IPv4Interface(value)
    if not any(device.network.subnet_of(net) for net in relay.LAN_NETWORKS):
        raise ValueError("the whole subnet must be private LAN or loopback")
    if device.ip in (device.network.network_address, device.network.broadcast_address):
        raise ValueError("expected a device address on a broadcast-capable subnet")
    return device


def discovery(device, path, *, idle=None):
    """Only count outbound discovery from this device to its own broadcast domains."""
    broadcasts = {"255.255.255.255", str(device.network.broadcast_address)}
    host = str(device.ip)
    queries = Counter()
    ports = Counter()
    framed_queries = Counter()
    framed_ports = Counter()
    all_ports = Counter()
    sources = set()
    protocols = {query: set() for query in QUERIES}
    unrecognized = 0

    def observe(record, inspected):
        nonlocal unrecognized
        if record["direction"] != "observed":
            raise ValueError("expected a passive capture, not a relay journal")
        src, sport = record["source"]
        dst, dport = record["destination"]
        if src != host or dst not in broadcasts:
            return
        all_ports[dport] += 1
        # Keep framed observations separate from all relay admission counters.
        framed = inspected.get("framed_command")
        if framed in QUERIES and sport and dport:
            framed_queries[framed] += 1
            framed_ports[dport] += 1
            return
        command = inspected.get("command", "").lower()
        if command not in QUERIES or not sport or not dport:
            unrecognized += 1
            return
        queries[command] += 1
        ports[dport] += 1
        sources.add(sport)
        protocols[command].update(inspected.get("protocol_fields", ()))

    trace = analyze.load_trace(path, on_datagram=observe)
    if trace.session_mode == "relay":
        raise ValueError("expected a passive capture, not a relay journal")
    if trace.capture_hosts is not None and host not in trace.capture_hosts:
        raise ValueError("the specified device was not selected in this capture")
    if trace.broadcast_prefix is not None and trace.broadcast_prefix != device.network.prefixlen:
        raise ValueError("the capture broadcast filter used a different subnet prefix")
    summary = trace.summary or {}
    consistent = summary.get("packets") == trace.packets
    complete = consistent and summary.get("stop_reason") == "duration" and trace.session_mode == "capture"
    # Each candidate must have been observed at least twice. A multi-port
    # search is ambiguous, including when a second port was only seen once.
    candidate = None
    if complete and len(ports) == 1:
        port = next(iter(ports))
        if max(queries.values()) >= 2 and port > 1023:
            candidate = port
    result = {
        "capture_counts_consistent": consistent, "capture_completed": complete,
        "stop_reason": summary.get("stop_reason"),
        "queries": dict(queries), "source_port_count": len(sources),
        "destination_port_count": len(ports), "destination_ports": dict(ports.most_common(16)),
        "framed_queries": dict(framed_queries),
        "framed_destination_ports": dict(framed_ports.most_common(16)),
        "other_broadcasts": unrecognized, "candidate_port": candidate,
        "protocol_fields_by_query": {q: sorted(protocols[q])[:16] for q in queries},
    }
    if idle is not None:
        background = set()
        idle_framed = Counter()

        def remember(record, inspected):
            if (record["direction"] == "observed" and record["source"][0] == host
                    and record["destination"][0] in broadcasts):
                background.add(record["destination"][1])
                framed = inspected.get("framed_command")
                if framed in QUERIES and record["source"][1] and record["destination"][1]:
                    idle_framed[framed] += 1

        baseline = analyze.load_trace(idle, on_datagram=remember)
        if (baseline.session_mode != "capture" or not baseline.summary
                or baseline.summary.get("stop_reason") != "duration"
                or baseline.summary.get("packets") != baseline.packets
                or baseline.capture_hosts != trace.capture_hosts
                or baseline.broadcast_prefix != trace.broadcast_prefix):
            raise ValueError("use a complete idle capture with the same device and broadcast filter")
        result["idle_framed_queries"] = dict(idle_framed)
        # A repeated unknown port is a lead for a second capture, never a route.
        result["repeated_ports_absent_while_idle"] = [
            port for port, count in all_ports.most_common()
            if count >= 2 and port > 1023 and port not in background
        ][:16] if complete else []
        result["candidate_seen_while_idle"] = candidate in background
        if candidate in background:
            result["candidate_port"] = None
    return result


def compare_searches(ps5, reference):
    # Compare client searches with client searches, never a request with an
    # unrelated server reply. Visible fields are observations, not wire formats.
    shared = sorted(ps5["queries"].keys() & reference["queries"].keys())
    protocols = {}
    for query in shared:
        left = ps5["protocol_fields_by_query"][query]
        right = reference["protocol_fields_by_query"][query]
        protocols[query] = "unknown"
        if len(left) == len(right) == 1:
            protocols[query] = "same" if left == right else "different"
    left_names = ps5["queries"].keys() | ps5.get("framed_queries", {}).keys()
    right_names = reference["queries"].keys() | reference.get("framed_queries", {}).keys()
    return {"shared_query_names": shared, "visible_protocol_by_query": protocols,
            "shared_query_names_including_framed": sorted(left_names & right_names)}


def matches_discovery(payload, profile):
    command = analyze.inspect_payload(payload).get("command", "").lower()
    return profile["queries"].get(command, 0) >= 2


def relay_report(path):
    """Return bounded counters without addresses, filenames, nonces or packet excerpts."""
    flows = {}
    replies = Counter()
    requests = Counter()
    outbound = "client_to_target"
    inbound = "target_to_client"

    def observe(record, inspected):
        direction = record["direction"]
        if direction not in (outbound, inbound):
            raise ValueError("expected a relay journal, not a passive capture")
        client, target = record["source"], record["destination"]
        if direction == inbound:
            client, target = target, client
        key = (tuple(client), tuple(target))
        if key not in flows and len(flows) >= 4:
            raise ValueError("more than four flows in a single relay journal")
        flow = flows.setdefault(key, Counter())
        flow[direction] += 1
        command = inspected.get("command", "").lower()
        if direction == outbound and command in QUERIES:
            requests[command] += 1
            flow[command] += 1
        elif direction == inbound:
            for query, answer in QUERIES.items():
                if command == answer and flow[query]:
                    replies[answer] += 1
                    flow[query] -= 1

    trace = analyze.load_trace(path, on_datagram=observe)
    if trace.session_mode == "capture":
        raise ValueError("expected a relay journal, not a passive capture")
    summary = trace.summary or {}
    consistent = (summary.get("stop_reason") in {"duration", "interrupted", "stopped",
                                                "packet_limit", "byte_limit", "network_error"}
                  and summary.get("bytes_forwarded") == trace.payload_bytes
                  and all(summary.get(d) == trace.directions[d] for d in (outbound, inbound))
                  and summary.get("client_ports_pinned", len(flows)) == len(flows))
    stage = "no_client_traffic"
    if trace.directions[outbound]:
        stage = "sent_to_host"
    if any(f[outbound] and f[inbound] for f in flows.values()):
        stage = "two_way_udp"
    if replies:
        stage = "discovery_response_observed"
    issues = []
    if not consistent:
        issues.append("missing_or_inconsistent_summary")
    if summary.get("dropped_new_endpoint"):
        issues.append("client_port_limit")
    for counter in ("dropped_before_discovery", "dropped_oversize", "dropped_no_client"):
        if summary.get(counter):
            issues.append(counter)
    if summary.get("network_errors") or summary.get("stop_reason") == "network_error":
        issues.append("network_error")
    if summary.get("dropped_rate") or summary.get("stop_reason") in {"packet_limit", "byte_limit"}:
        issues.append("transport_limit")
    return {"stage": stage, "issues": issues, "summary": summary,
            "flows": [{outbound: f[outbound], inbound: f[inbound]} for f in flows.values()],
            "visible_queries": dict(requests), "subsequent_response_names": dict(replies),
            "limitation": LIMIT}


def bridge_config(args, client, profile):
    target = ipaddress.IPv4Address(relay.lan_address(args.target))
    if target not in client.network or target in (client.ip, client.network.network_address,
                                                    client.network.broadcast_address):
        raise ValueError("target must be a separate unicast host on the console subnet")
    if not 1024 <= args.target_port <= 65535:
        raise ValueError("supply the observed T5 net_port in 1024..65535")
    port = profile["candidate_port"]
    if port is None:
        raise ValueError("no unique repeated discovery port in a complete PS5 capture; inspect discover output")
    listen = "127.0.0.1" if client.ip.is_loopback else "0.0.0.0"
    config = relay.RelayConfig(client=str(client.ip), target=str(target), target_port=args.target_port,
                               listen=listen, listen_port=port, output=args.output,
                               max_client_ports=args.max_client_ports, duration=args.duration)
    config.validate()
    return config


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=LIMIT)
    modes = parser.add_subparsers(dest="action", required=True)
    discover = modes.add_parser("discover", help="compare passive console and optional PC client searches offline")
    bridge = modes.add_parser("bridge", help="relay live traffic on one observed PS5 port to a single T5 PC")
    report = modes.add_parser("report", help="summarize an existing relay journal offline")
    report.add_argument("journal", type=Path)
    for mode in (discover, bridge):
        mode.add_argument("--ps5", nargs=2, metavar=("IP/PREFIX", "SEARCH.jsonl"), required=True)
        mode.add_argument("--idle", type=Path, help="optional PS5 capture with the LAN search closed")
    for flag in ("--t5", "--steam"):
        discover.add_argument(flag, nargs=2, metavar=("IP/PREFIX", "SEARCH.jsonl"))
    bridge.add_argument("--target", required=True, help="T5 host LAN IPv4")
    bridge.add_argument("--target-port", required=True, type=int, help="T5 host net_port")
    bridge.add_argument("--max-client-ports", type=int, default=1, choices=range(1, 5))
    bridge.add_argument("--duration", type=int, default=120)
    bridge.add_argument("--output", type=Path, required=True, help="new private relay journal")
    args = parser.parse_args(argv)
    try:
        if args.action == "report":
            result = relay_report(args.journal)
        else:
            client = lan_interface(args.ps5[0])
            ps5 = discovery(client, args.ps5[1], idle=args.idle)
            if args.action == "discover":
                result = {"ps5": ps5, "limitation": LIMIT}
                for label in ("t5", "steam"):
                    reference = getattr(args, label)
                    if reference:
                        other = discovery(lan_interface(reference[0]), reference[1])
                        result[label] = other
                        result["ps5_vs_" + label] = compare_searches(ps5, other)
            else:
                config = bridge_config(args, client, ps5)
                relay.run_relay(
                    config, accept_initial=lambda payload: matches_discovery(payload, ps5),
                    ready_callback=lambda bound: print(
                        f"UDP {bound[1]} -> T5 port {config.target_port}. Start a new PS5 search now.",
                        file=sys.stderr, flush=True),
                )
                result = relay_report(args.output)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"compat: {exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return int("network_error" in result.get("issues", []))


if __name__ == "__main__":
    raise SystemExit(main())
