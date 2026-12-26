#!/usr/bin/env python3
"""Compare outbound IPv4 UDP broadcasts in two private capture.py journals offline.

The PC source-port filter cannot identify an application. Only broadcasts are
compared. Direct queries have a plain OOB header. Sharing a query name does
not establish game compatibility.
"""

import argparse
from collections import Counter
import ipaddress
import json
import math

if __package__:
    from . import analyze
else:
    import analyze


NANOSECONDS = 1_000_000_000
TOP = 16
LAN_NETWORKS = tuple(ipaddress.IPv4Network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
))


def device_address(value):
    if "/" not in value:
        raise ValueError("use an IPv4 address with its actual prefix")
    device = ipaddress.IPv4Interface(value)
    if not any(device.network.subnet_of(net) for net in LAN_NETWORKS):
        raise ValueError("expected an RFC1918 or loopback subnet")
    if device.ip in (device.network.network_address, device.network.broadcast_address):
        raise ValueError("expected a device address")
    return device


def offset_ns(seconds):
    if not math.isfinite(seconds) or not 0 <= seconds < 2**64 / NANOSECONDS:
        raise ValueError("invalid time offset")
    return round(seconds * NANOSECONDS)


class Broadcasts:
    """Keep numeric distributions and private fingerprints for exact comparisons."""

    def __init__(self):
        self.source_ports = Counter()
        self.destination_ports = Counter()
        self.payload_sizes = Counter()
        self.patterns = Counter()
        self.payloads = Counter()
        self.direct_queries = Counter()
        self.framed_queries = Counter()

    def add(self, source, destination, size, fingerprint, direct=None, framed=None):
        self.source_ports[source] += 1
        self.destination_ports[destination] += 1
        self.payload_sizes[size] += 1
        self.patterns[source, destination, size] += 1
        self.payloads[fingerprint] += 1
        if source and destination:
            if direct in analyze.DISCOVERY_RESPONSES:
                self.direct_queries[direct] += 1
            if framed in analyze.DISCOVERY_RESPONSES:
                self.framed_queries[framed] += 1

    def report(self, duration):
        packets = self.payloads.total()
        return {
            "packets": packets, "packets_per_second": round(packets / duration, 6),
            "distinct_payloads": len(self.payloads),
            "direct_queries": dict(self.direct_queries), "framed_queries": dict(self.framed_queries),
            "source_port_count": len(self.source_ports), "source_ports": dict(self.source_ports.most_common(TOP)),
            "destination_port_count": len(self.destination_ports),
            "destination_ports": dict(self.destination_ports.most_common(TOP)),
            "payload_size_count": len(self.payload_sizes), "payload_sizes": dict(self.payload_sizes.most_common(TOP)),
            "frequent_broadcasts": [
                {"source_port": src, "destination_port": dst, "payload_bytes": size,
                 "packets": count, "packets_per_second": round(count / duration, 6)}
                for (src, dst, size), count in self.patterns.most_common(TOP)
            ],
        }


def read_capture(device, path, *, ports=None, start=0, end=None):
    """Collect just the selected device's broadcasts, retaining no payload bytes."""
    host = str(device.ip)
    broadcasts = {str(device.network.broadcast_address), "255.255.255.255"}
    rows = []
    previous_ns = 0

    def observe(record, inspected):
        nonlocal previous_ns
        timestamp = record["timestamp_ns"]
        if timestamp < previous_ns:
            raise ValueError("capture timestamps run backwards")
        previous_ns = timestamp
        source, sport = record["source"]
        destination, dport = record["destination"]
        if source == host and destination in broadcasts:
            rows.append((timestamp, sport, dport, inspected["size"], inspected["sha256"],
                         inspected.get("command", "").lower(), inspected.get("framed_command")))

    trace = analyze.load_trace(path, on_datagram=observe)
    if trace.session_mode != "capture" or host not in (trace.capture_hosts or ()):
        raise ValueError("expected a passive capture for the selected device")
    if trace.broadcast_prefix is not None and trace.broadcast_prefix != device.network.prefixlen:
        raise ValueError("capture subnet prefix mismatch")
    summary = trace.summary or {}
    if summary.get("packets") != trace.packets or summary.get("stop_reason") not in (
        "duration", "max_frames", "max_bytes", "max_packets", "interrupted",
    ):
        raise ValueError("missing or inconsistent capture summary")
    begin, finish = trace.session_ns, trace.summary_ns
    if type(begin) is not int or type(finish) is not int or not 0 <= begin < finish < 2**64:
        raise ValueError("expected capture start and end timestamps")
    if trace.packets and not begin <= trace.first_ns <= trace.last_ns <= finish:
        raise ValueError("datagram outside capture interval")

    # The first datagram may arrive long after the capture started.
    left = offset_ns(start)
    right = offset_ns(end) if end is not None else finish - begin
    if not 0 <= left < right <= finish - begin:
        raise ValueError("window must fit inside the capture")
    all_ports, selected = Broadcasts(), Broadcasts()
    for timestamp, sport, dport, size, fingerprint, direct, framed in rows:
        if timestamp < begin + left or (end is not None and timestamp >= begin + right):
            continue
        all_ports.add(sport, dport, size, fingerprint, direct, framed)
        if ports is not None and sport in ports:
            selected.add(sport, dport, size, fingerprint, direct, framed)
    window = {"start": left / NANOSECONDS, "end": right / NANOSECONDS,
              "duration_seconds": (right - left) / NANOSECONDS,
              "capture_completed": summary["stop_reason"] == "duration"}
    return all_ports, selected, window


def compare(first, second):
    # Count both distinct datagrams and occurrences without double counting repeats.
    exact = first.payloads & second.payloads
    result = {"common_exact_payloads": len(exact), "paired_exact_packets": exact.total()}
    for name in ("source_ports", "destination_ports", "payload_sizes"):
        overlap = getattr(first, name) & getattr(second, name)
        result["common_" + name] = dict(overlap.most_common(TOP))
        result["common_" + name + "_count"] = len(overlap)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("--ps5", "--pc"):
        parser.add_argument(label, required=True, nargs=2, metavar=("IP/PREFIX", "TRACE.jsonl"))
    parser.add_argument("--pc-ports", required=True, type=int, nargs="+", help="PC source ports, 1..65535")
    parser.add_argument("--start", type=float, default=0, help="inclusive seconds after PC capture start")
    parser.add_argument("--end", type=float, help="exclusive seconds after PC capture start")
    parser.add_argument("--ps5-start", type=float, default=0, help="inclusive seconds after PS5 capture start")
    parser.add_argument("--ps5-end", type=float, help="exclusive seconds after PS5 capture start")
    args = parser.parse_args(argv)
    ports = set(args.pc_ports)
    if not all(1 <= port <= 65535 for port in ports):
        parser.error("PC source ports must be in 1..65535")
    try:
        ps5, _, ps5_window = read_capture(device_address(args.ps5[0]), args.ps5[1],
                                          start=args.ps5_start, end=args.ps5_end)
        pc, selected, pc_window = read_capture(device_address(args.pc[0]), args.pc[1], ports=ports,
                                              start=args.start, end=args.end)
    except (OSError, ValueError):
        # Underlying file and parser errors can contain private paths and addresses.
        parser.error("check capture files, devices, subnet prefixes, summaries and time windows")
    report = {
        "ps5_window": ps5_window, "pc_window": pc_window,
        "ps5": ps5.report(ps5_window["duration_seconds"]),
        "pc_all": pc.report(pc_window["duration_seconds"]),
        "pc_selected": selected.report(pc_window["duration_seconds"]),
        "pc_source_port_filter": sorted(ports)[:TOP], "pc_source_port_filter_count": len(ports),
        "ps5_vs_pc_all": compare(ps5, pc), "ps5_vs_pc_selected": compare(ps5, selected),
        "list_limit": TOP, "broadcasts_only": True, "application_identified": False,
        "compatibility_established": False,
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
