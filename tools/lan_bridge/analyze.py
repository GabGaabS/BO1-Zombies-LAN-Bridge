#!/usr/bin/env python3
"""Summarize and compare bounded LAN bridge JSONL traces without sending traffic."""

import argparse
import base64
import binascii
from collections import Counter
from dataclasses import dataclass, field
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import sys

if __package__:
    from . import discovery
else:
    import discovery

MAX_LINE_BYTES = 100000
MAX_FILE_BYTES = 268435456
MAX_RECORDS = 200010
MAX_UDP_PAYLOAD = 65507
DIRECTIONS = ("observed", "client_to_target", "target_to_client")
SUMMARY_COUNTERS = (
    "packets", "frames_examined", "client_to_target", "target_to_client", "bytes_forwarded",
    "dropped_wrong_client", "dropped_new_endpoint", "dropped_oversize", "dropped_rate",
    "dropped_no_client", "dropped_before_discovery", "network_errors", "client_ports_pinned",
)
STOP_REASONS = (
    "duration", "interrupted", "max_frames", "max_packets", "max_bytes",
    "stopped", "packet_limit", "byte_limit", "network_error",
)
COMMAND = re.compile(rb"^([A-Za-z_][A-Za-z0-9_]{0,63})(?=[\s\x00\\]|$)")
PROTOCOL = re.compile(rb"\\protocol\\([0-9]{1,10})(?=[\\\x00\r\n]|$)")
DISCOVERY_RESPONSES = {"getinfo": "inforesponse", "getstatus": "statusresponse"}
FRAMED_GETINFO_PREFIX = discovery.FRAMED_GETINFO_PREFIX
INFO_RESPONSE = discovery.INFO_RESPONSE
FRAMED_INFO_RESPONSE = discovery.FRAMED_INFO_RESPONSE
LIMITATION = (
    "This report describes observed bytes only. Matching packets, visible lobbies "
    "and equal protocol numbers do not establish game compatibility. Binary payloads "
    "have not been decrypted, decompressed or translated."
)


def inspect_payload(payload):
    result = {"prefix_hex": payload[:16].hex(), "sha256": hashlib.sha256(payload).hexdigest(),
              "kind": "binary_or_unknown", "size": len(payload)}
    if not payload:
        result["kind"] = "empty"
    elif discovery.t5_query(payload) is not None:
        # Passive observation only. The last two bytes are opaque. The relay
        # requires a direct OOB command and never consults framed_command.
        result["kind"] = "framed_getinfo_candidate"
        result["framed_command"] = "getinfo"
    elif payload.startswith(FRAMED_INFO_RESPONSE):
        # A reply seen on the requesting PC. Never treat it as a direct
        # command or put the console's session data in a summary.
        result["kind"] = "framed_info_response_candidate"
        result["framed_command"] = "inforesponse"
    elif payload.startswith(b"\xff\xff\xff\xff"):
        result["kind"] = "oob_binary_candidate"
        command = COMMAND.match(payload[4:])
        if command:
            result["kind"] = "oob_text"
            result["command"] = command.group(1).decode("ascii")
        # Retain the old heuristic only for other OOB messages. A listing is
        # structured, and a field value can itself be the word "protocol".
        if not payload.startswith(INFO_RESPONSE):
            protocols = PROTOCOL.findall(payload[4:])
            if protocols:
                result["protocol_fields"] = sorted({value.decode("ascii") for value in protocols})
    if payload.startswith((INFO_RESPONSE, FRAMED_INFO_RESPONSE)):
        try:
            values = discovery.fields(payload, framed=payload.startswith(FRAMED_INFO_RESPONSE))
        except ValueError:
            result["invalid_info_fields"] = True
        else:
            if b"protocol" in values:
                result["protocol_fields"] = [values[b"protocol"].decode("ascii")]
    return result


def ipv4(value):
    if not isinstance(value, str):
        raise ValueError("expected an IPv4 string")
    try:
        return str(ipaddress.IPv4Address(value))
    except ipaddress.AddressValueError as exc:
        raise ValueError("invalid IPv4 address") from exc


def endpoint(value):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("endpoint must be [IPv4, port]")
    address = ipv4(value[0])
    if isinstance(value[1], bool) or not isinstance(value[1], int) or not 0 <= value[1] <= 65535:
        raise ValueError("endpoint port must be 0..65535")
    return f"{address}:{value[1]}"


def read_summary(record):
    """Keep only known diagnostics. Counts reported by the writer stay separate from observed data."""
    result = {}
    for key in ("stop_reason", "reason"):
        if key in record:
            reason = record[key]
            if reason not in STOP_REASONS or result.get("stop_reason", reason) != reason:
                raise ValueError("invalid or conflicting summary stop reason")
            result["stop_reason"] = reason
    for key in SUMMARY_COUNTERS:
        if key in record:
            value = record[key]
            if type(value) is not int or not 0 <= value <= 0xFFFFFFFFFFFFFFFF:
                raise ValueError(f"summary {key} must be an integer in 0..2**64-1")
            result[key] = value
    return result


@dataclass
class TraceSummary:
    path: str
    packets: int = 0
    payload_bytes: int = 0
    min_size: int | None = None
    max_size: int = 0
    first_ns: int | None = None
    last_ns: int | None = None
    directions: Counter = field(default_factory=Counter)
    routes: Counter = field(default_factory=Counter)
    kinds: Counter = field(default_factory=Counter)
    prefixes: Counter = field(default_factory=Counter)
    commands: Counter = field(default_factory=Counter)
    protocol_fields: set = field(default_factory=set)
    hashes: set = field(default_factory=set)
    hashes_by_direction: dict = field(default_factory=lambda: {direction: set() for direction in DIRECTIONS})
    summary: dict | None = None
    session_mode: str | None = None
    session_ns: int | None = None
    summary_ns: int | None = None
    capture_hosts: tuple[str, ...] | None = field(default=None, repr=False)
    capture_interface: str | None = field(default=None, repr=False)
    broadcast_prefix: int | None = None
    _relay_client: str | None = field(default=None, repr=False)
    _relay_target: str | None = field(default=None, repr=False)

    @property
    def summary_seen(self):
        return self.summary is not None

    def read_session(self, record):
        self.session_ns = record.get("timestamp_ns")
        if "mode" not in record:
            return
        if record["mode"] not in ("capture", "relay"):
            raise ValueError("unrecognized session mode")
        self.session_mode = record["mode"]
        if self.session_mode == "capture":
            if "interface" in record:
                interface = record["interface"]
                if not isinstance(interface, str) or not interface.strip():
                    raise ValueError("invalid capture interface")
                self.capture_interface = interface
            if "hosts" in record:
                hosts = record["hosts"]
                if not isinstance(hosts, list) or not hosts:
                    raise ValueError("invalid capture host list")
                self.capture_hosts = tuple(ipv4(host) for host in hosts)
            if "broadcast_prefix" in record:
                prefix = record["broadcast_prefix"]
                if type(prefix) is not int or not 1 <= prefix <= 30 or len(self.capture_hosts or ()) != 1:
                    raise ValueError("invalid broadcast filter in the capture session")
                self.broadcast_prefix = prefix
        if self.session_mode == "relay":
            if "client" in record:
                self._relay_client = ipv4(record["client"])
            if "target" in record:
                self._relay_target = endpoint(record["target"])

    def add(self, record, *, on_payload=None):
        timestamp = record.get("timestamp_ns")
        if isinstance(timestamp, bool) or not isinstance(timestamp, int) or not 0 <= timestamp <= 0xFFFFFFFFFFFFFFFF:
            raise ValueError("datagram timestamp_ns must be an integer in 0..2**64-1")
        direction = record.get("direction")
        if direction not in DIRECTIONS:
            raise ValueError("unrecognized datagram direction")
        source, destination = endpoint(record.get("source")), endpoint(record.get("destination"))
        if self.session_mode == "capture" and direction != "observed":
            raise ValueError("capture session requires observed datagrams")
        if self.session_mode == "relay":
            if direction == "observed":
                raise ValueError("relay session requires a forwarding direction")
            client_ip, target = record["source"][0], destination
            if direction == "target_to_client":
                client_ip, target = record["destination"][0], source
            if self._relay_client is not None and client_ip != self._relay_client:
                raise ValueError("datagram client IP differs from the relay session")
            if self._relay_target is not None and target != self._relay_target:
                raise ValueError("datagram target endpoint differs from the relay session")
        encoded = record.get("payload_b64")
        if not isinstance(encoded, str) or len(encoded) > 87344:
            raise ValueError("payload_b64 must be bounded base64 text")
        try:
            payload = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("payload_b64 is not valid base64") from exc
        if len(payload) > MAX_UDP_PAYLOAD:
            raise ValueError("payload exceeds the IPv4 UDP maximum")
        if on_payload is not None:
            on_payload(self, record, payload)
        inspected = inspect_payload(payload)
        size = inspected["size"]
        self.packets += 1
        self.payload_bytes += size
        self.min_size = size if self.min_size is None else min(self.min_size, size)
        self.max_size = max(self.max_size, size)
        self.first_ns = timestamp if self.first_ns is None else min(self.first_ns, timestamp)
        self.last_ns = timestamp if self.last_ns is None else max(self.last_ns, timestamp)
        self.directions[direction] += 1
        self.routes[f"{source} -> {destination}"] += 1
        self.kinds[inspected["kind"]] += 1
        self.prefixes[inspected["prefix_hex"]] += 1
        self.hashes.add(inspected["sha256"])
        self.hashes_by_direction[direction].add(inspected["sha256"])
        if "command" in inspected:
            self.commands[inspected["command"]] += 1
        self.protocol_fields.update(inspected.get("protocol_fields", ()))
        return inspected

    def as_dict(self):
        return {
            "path": self.path, "packets": self.packets, "payload_bytes": self.payload_bytes,
            "duration_seconds": round((self.last_ns - self.first_ns) / 1e9, 6) if self.packets else 0,
            "payload_sizes": {"minimum": self.min_size, "maximum": self.max_size if self.packets else None,
                              "average": round(self.payload_bytes / self.packets, 2) if self.packets else None},
            "directions": dict(self.directions), "top_routes": dict(self.routes.most_common(20)),
            "payload_kinds": dict(self.kinds), "top_prefixes_hex": dict(self.prefixes.most_common(20)),
            "oob_commands": dict(self.commands.most_common(20)), "plaintext_protocol_fields": sorted(self.protocol_fields)[:20],
            "plaintext_protocol_field_count": len(self.protocol_fields), "summary_record_present": self.summary_seen,
            "session_mode": self.session_mode, "summary": self.summary,
            "unique_payloads": len(self.hashes), "limitation": LIMITATION,
        }


def load_trace(path, *, on_datagram=None, on_payload=None):
    """Provide validated bytes or inspection results to streaming observers."""
    path = Path(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{path}: trace exceeds the 256 MiB analysis limit")
    summary = TraceSummary(str(path))
    total_read = 0
    with path.open("rb") as source:
        line_number = 0
        while True:
            line = source.readline(MAX_LINE_BYTES + 1)
            if not line:
                break
            line_number += 1
            total_read += len(line)
            try:
                if len(line) > MAX_LINE_BYTES or total_read > MAX_FILE_BYTES:
                    raise ValueError("trace or record exceeds the analysis size limit")
                if line_number > MAX_RECORDS:
                    raise ValueError("trace exceeds the 200010-record analysis limit")
                record = json.loads(line)
                if not isinstance(record, dict) or not isinstance(record.get("event"), str):
                    raise ValueError("record must be an object with an event string")
                if summary.summary_seen:
                    raise ValueError("the summary must be the final record")
                if record["event"] == "session":
                    if line_number != 1:
                        raise ValueError("the session must be the first record")
                    summary.read_session(record)
                elif record["event"] == "datagram":
                    inspected = summary.add(record, on_payload=on_payload)
                    if on_datagram is not None:
                        on_datagram(record, inspected)
                elif record["event"] == "summary":
                    summary.summary = read_summary(record)
                    summary.summary_ns = record.get("timestamp_ns")
            except (ValueError, TypeError, RecursionError, UnicodeError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
    return summary


def compare_traces(first, second):
    return {
        "first": first.path, "second": second.path,
        "common_exact_payloads": len(first.hashes.intersection(second.hashes)),
        "common_exact_payloads_by_direction": {
            direction: len(first.hashes_by_direction[direction] & second.hashes_by_direction[direction])
            for direction in DIRECTIONS
        },
        "only_first_exact_payloads": len(first.hashes.difference(second.hashes)),
        "only_second_exact_payloads": len(second.hashes.difference(first.hashes)),
        "common_oob_commands": sorted(set(first.commands).intersection(second.commands)),
        "first_plaintext_protocol_fields": sorted(first.protocol_fields)[:20],
        "second_plaintext_protocol_fields": sorted(second.protocol_fields)[:20],
        "limitation": LIMITATION,
    }


def print_text(report):
    for trace in report["traces"]:
        print(f"Trace: {trace['path']}")
        if trace["session_mode"]:
            print(f"  Session mode: {trace['session_mode']}")
        print(f"  UDP datagrams: {trace['packets']}; payload bytes: {trace['payload_bytes']}; observed span: {trace['duration_seconds']} s")
        print(f"  Payload sizes: {trace['payload_sizes']}; unique payloads: {trace['unique_payloads']}")
        print(f"  Directions: {trace['directions']}")
        print(f"  Visible OOB commands: {trace['oob_commands']}")
        print(f"  Visible protocol fields: {trace['plaintext_protocol_fields']}")
        print(f"  Payload kinds: {trace['payload_kinds']}")
        print(f"  First 16 payload bytes (hex, common prefixes): {trace['top_prefixes_hex']}")
        if not trace["summary_record_present"]:
            print("  No summary record: this trace may be incomplete.")
        elif trace["summary"]:
            print("  Writer summary: " + ", ".join(f"{key}={value}" for key, value in trace["summary"].items()))
        if not trace["packets"]:
            print("  No UDP datagrams observed; switched-LAN visibility and capture filters may explain this.")
        for route, count in trace["top_routes"].items():
            print(f"  {count:>6}  {route}")
    if "comparison" in report:
        comparison = report["comparison"]
        print(f"Exact distinct payloads in both traces: {comparison['common_exact_payloads']}")
        print(f"Exact matches by direction: {comparison['common_exact_payloads_by_direction']}")
        print(f"Only first / only second: {comparison['only_first_exact_payloads']} / {comparison['only_second_exact_payloads']}")
        print(f"Common visible OOB commands: {comparison['common_oob_commands']}")
    print(LIMITATION)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=LIMITATION)
    parser.add_argument("trace", help="capture.py or relay.py JSONL trace")
    parser.add_argument("--compare", help="second JSONL trace to compare")
    parser.add_argument("--json", action="store_true", help="emit a bounded JSON summary")
    args = parser.parse_args(argv)
    try:
        first = load_trace(args.trace)
        report = {"traces": [first.as_dict()]}
        if args.compare:
            second = load_trace(args.compare)
            report["traces"].append(second.as_dict())
            report["comparison"] = compare_traces(first, second)
    except (OSError, ValueError) as exc:
        print(f"Analysis failed: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=True))
    else:
        print_text(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
