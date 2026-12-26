#!/usr/bin/env python3
"""Bounded, passive IPv4/UDP capture for an explicitly selected LAN host."""

import argparse
import base64
import ipaddress
import json
import os
import socket
import struct
import sys
import time

MAX_UDP_PAYLOAD = 65507
LAN_NETWORKS = tuple(ipaddress.IPv4Network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"
))
VISIBILITY_NOTE = (
    "A server on a switched LAN normally sees broadcasts and traffic addressed to "
    "it, not unicast traffic between the PS5 and another PC. An empty trace does "
    "not prove that the game sends no packets. Only complete, unfragmented IPv4/UDP "
    "is recorded; IPv6 and IP fragments are ignored."
)


def parse_ethernet_udp(frame):
    """Return a complete, unfragmented IPv4/UDP datagram, or None."""
    if len(frame) < 14:
        return None
    offset = 14
    ether_type = struct.unpack_from("!H", frame, 12)[0]
    vlan_count = 0
    while ether_type in (0x8100, 0x88A8, 0x9100):
        if vlan_count == 2 or len(frame) < offset + 4:
            return None
        ether_type = struct.unpack_from("!H", frame, offset + 2)[0]
        offset += 4
        vlan_count += 1
    if ether_type != 0x0800 or len(frame) < offset + 20:
        return None
    version_ihl = frame[offset]
    header_length = (version_ihl & 15) * 4
    if version_ihl >> 4 != 4 or header_length < 20:
        return None
    total_length = struct.unpack_from("!H", frame, offset + 2)[0]
    fragment = struct.unpack_from("!H", frame, offset + 6)[0]
    if (
        total_length < header_length + 8
        or len(frame) < offset + total_length
        or fragment & 0x3FFF
        or frame[offset + 9] != 17
    ):
        return None
    udp_offset = offset + header_length
    source_port, destination_port, udp_length = struct.unpack_from("!HHH", frame, udp_offset)
    if udp_length < 8 or udp_length > total_length - header_length:
        return None
    source = socket.inet_ntoa(frame[offset + 12 : offset + 16])
    destination = socket.inet_ntoa(frame[offset + 16 : offset + 20])
    payload = frame[udp_offset + 8 : udp_offset + udp_length]
    return {"source": [source, source_port], "destination": [destination, destination_port], "payload": payload}


def lan_ipv4(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as exc:
        raise argparse.ArgumentTypeError("expected a literal IPv4 address") from exc
    if not (address.is_private or address.is_loopback) or address.is_unspecified or address.is_multicast or address.is_reserved:
        raise argparse.ArgumentTypeError("expected a private LAN or loopback IPv4 address")
    return str(address)


def bounded_int(minimum, maximum):
    def parse(value):
        try:
            result = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError("expected an integer") from exc
        if not minimum <= result <= maximum:
            raise argparse.ArgumentTypeError(f"expected {minimum}..{maximum}")
        return result
    return parse


def broadcast_destinations(hosts, prefix):
    """Validate the entire subnet before opening a raw socket or creating a journal."""
    if len(hosts) != 1:
        raise ValueError("--broadcast-prefix requires exactly one --host")
    if type(prefix) is not int or not 8 <= prefix <= 30:
        raise ValueError("--broadcast-prefix must be an integer from 8 to 30")
    device = ipaddress.IPv4Interface((hosts[0], prefix))
    if not any(device.network.subnet_of(network) for network in LAN_NETWORKS):
        raise ValueError("the entire subnet must be RFC1918 or loopback")
    if device.ip in (device.network.network_address, device.network.broadcast_address):
        raise ValueError("--host must be a device address on the specified subnet")
    return {str(device.network.broadcast_address), "255.255.255.255"}


def capture(args):
    prefix = getattr(args, "broadcast_prefix", None)
    broadcasts = broadcast_destinations(args.host, prefix) if prefix is not None else None
    if not hasattr(socket, "AF_PACKET"):
        raise RuntimeError("passive capture requires Linux AF_PACKET; analyze.py also works on Windows")
    hosts = set(args.host)
    packets = 0
    scanned = 0
    written = 0
    reason = "duration"
    # No promiscuous mode, forwarding, interface changes or system-wide capabilities are enabled.
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003)) as receiver:
        receiver.bind((args.interface, 0))
        with open(args.output, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
            def emit(record, reserve=2048):
                nonlocal written
                line = (json.dumps(record, separators=(",", ":")) + "\n").encode("ascii")
                if written + len(line) + reserve > args.max_bytes:
                    return False
                output.write(line)
                written += len(line)
                return True

            # Start the measurement only once the socket and journal are ready.
            session = {"event": "session", "mode": "capture", "timestamp_ns": time.time_ns(),
                       "interface": args.interface, "hosts": sorted(hosts), "visibility_note": VISIBILITY_NOTE}
            started = time.monotonic()
            deadline = started + args.duration
            if broadcasts is not None:
                session["broadcast_prefix"] = prefix
            if not emit(session):
                raise ValueError("byte budget is too small for session metadata")
            try:
                while (remaining := deadline - time.monotonic()) > 0:
                    if scanned >= args.max_frames:
                        reason = "max_frames"
                        break
                    receiver.settimeout(min(0.5, remaining))
                    try:
                        frame = receiver.recv(65557)
                    except socket.timeout:
                        continue
                    # A blocked recv may resume at or beyond the exclusive deadline.
                    received_ns = time.time_ns()
                    if time.monotonic() >= deadline:
                        break
                    scanned += 1
                    datagram = parse_ethernet_udp(frame)
                    if datagram is None:
                        continue
                    source = datagram["source"][0]
                    destination = datagram["destination"][0]
                    if broadcasts is not None:
                        if source not in hosts or destination not in broadcasts:
                            continue
                    elif source not in hosts and destination not in hosts:
                        continue
                    record = {
                        "event": "datagram", "direction": "observed", "timestamp_ns": received_ns,
                        "source": datagram["source"], "destination": datagram["destination"],
                        "payload_b64": base64.b64encode(datagram["payload"]).decode("ascii"),
                    }
                    if not emit(record):
                        reason = "max_bytes"
                        break
                    packets += 1
                    if packets >= args.max_packets:
                        reason = "max_packets"
                        break
            except KeyboardInterrupt:
                reason = "interrupted"
            summary = {"event": "summary", "mode": "capture", "timestamp_ns": time.time_ns(), "packets": packets,
                       "frames_examined": scanned, "elapsed_seconds": round(time.monotonic() - started, 3), "stop_reason": reason}
            if not emit(summary, reserve=0):
                raise RuntimeError("could not write capture summary within byte budget")
    return summary


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, epilog=VISIBILITY_NOTE)
    parser.add_argument("--interface", required=True, help="Linux Ethernet/Wi-Fi interface, for example enp1s0")
    parser.add_argument("--host", required=True, action="append", type=lan_ipv4,
                        help="capture UDP only when this LAN IPv4 is source or destination; repeat for PS5 and PC")
    parser.add_argument("--broadcast-prefix", type=bounded_int(8, 30), metavar="N",
                        help="record only broadcasts sent by a single --host, using its actual subnet prefix (e.g. 24)")
    parser.add_argument("--output", required=True, help="new JSONL file; existing files are never overwritten")
    parser.add_argument("--duration", type=bounded_int(1, 3600), default=120, help="seconds, default 120 (maximum 3600)")
    parser.add_argument("--max-packets", type=bounded_int(1, 200000), default=20000)
    parser.add_argument("--max-frames", type=bounded_int(1, 1000000), default=200000,
                        help="stop after examining this many frames, including filtered traffic; default 200000")
    parser.add_argument("--max-bytes", type=bounded_int(4096, 134217728), default=33554432,
                        help="maximum trace bytes, default 32 MiB, maximum 128 MiB")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    print(VISIBILITY_NOTE, file=sys.stderr)
    try:
        summary = capture(args)
    except PermissionError:
        print("Capture needs permission for a Linux raw socket and the output file. Run this capture command with sudo if appropriate; no capability is installed.", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Capture failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
