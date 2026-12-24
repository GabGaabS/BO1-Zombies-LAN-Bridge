#!/usr/bin/env python3
"""Bounded, single-client LAN UDP relay; payloads are forwarded unchanged.

This is a diagnostic transport, not a BO1 protocol translator or an
authentication implementation. It never advertises an invented game session.
"""

from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import selectors
import socket
import time
from typing import Callable, Optional


LAN_NETWORKS = tuple(ipaddress.IPv4Network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"
))
UDP_PAYLOAD_LIMIT = 65507


def lan_address(value: str, *, allow_any: bool = False) -> str:
    """Accept literal RFC1918/loopback IPv4 addresses, never resolve hostnames."""
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as exc:
        raise ValueError("a literal LAN IPv4 address is required") from exc
    if allow_any and address.is_unspecified:
        return str(address)
    if not any(address in network for network in LAN_NETWORKS):
        raise ValueError("only RFC1918 or loopback IPv4 addresses are allowed")
    return str(address)


@dataclass(frozen=True)
class RelayConfig:
    client: str
    target: str
    output: Path
    listen_port: int
    target_port: int
    listen: str = "127.0.0.1"
    duration: float = 120.0
    max_packets: int = 2000
    max_bytes: int = 8 * 1024 * 1024
    packets_per_second: int = 200
    max_payload: int = UDP_PAYLOAD_LIMIT
    max_client_ports: int = 1

    def validate(self) -> None:
        lan_address(self.client)
        lan_address(self.target)
        lan_address(self.listen, allow_any=True)
        for name, value, low, high in (
            ("listen_port", self.listen_port, 0, 65535),
            ("target_port", self.target_port, 1, 65535),
            ("max_packets", self.max_packets, 1, 20000),
            ("max_bytes", self.max_bytes, 1, 128 * 1024 * 1024),
            ("packets_per_second", self.packets_per_second, 1, 2000),
            ("max_payload", self.max_payload, 1, UDP_PAYLOAD_LIMIT),
            ("max_client_ports", self.max_client_ports, 1, 4),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"{name} must be between {low} and {high}")
        if not 0 < self.duration <= 3600:
            raise ValueError("duration must be greater than 0 and at most 3600 seconds")
        if self.listen == self.target and self.listen_port == self.target_port:
            raise ValueError("the relay cannot target its own listening endpoint")
        if self.listen == "0.0.0.0" and self.target_port == self.listen_port:
            # A loopback destination certainly resolves to this very listener.
            if ipaddress.IPv4Address(self.target).is_loopback:
                raise ValueError("the wildcard listener would receive its own traffic")


class _RateLimit:
    def __init__(self, rate: int, now: float):
        self.rate = rate
        self.tokens = float(rate)
        self.updated = now

    def accepts(self, now: float) -> bool:
        self.tokens = min(float(self.rate), self.tokens + (now - self.updated) * self.rate)
        self.updated = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


def run_relay(
    config: RelayConfig,
    stop_event=None,
    ready_callback: Optional[Callable[[tuple[str, int]], None]] = None,
    *,
    accept_initial: Optional[Callable[[bytes], bool]] = None,
) -> dict:
    """Run until a bound is reached; an optional Event enables clean test shutdown.

    ``ready_callback`` receives the bound frontend address after the sockets
    and exclusive journal are ready. Each accepted source port stays pinned
    to its own connected target socket for the entire session.
    If supplied, ``accept_initial`` filters client datagrams until the first
    successful forward. Subsequent ports still share the same client IP and limits.
    """
    config.validate()
    target = (config.target, config.target_port)
    output = Path(config.output)
    counts = {
        "client_to_target": 0, "target_to_client": 0, "bytes_forwarded": 0,
        "dropped_wrong_client": 0, "dropped_new_endpoint": 0,
        "dropped_oversize": 0, "dropped_rate": 0, "dropped_no_client": 0,
        "dropped_before_discovery": 0, "network_errors": 0,
    }
    reason = "duration"
    pinned: dict[tuple[str, int], socket.socket] = {}
    started = time.monotonic()
    deadline = started + config.duration
    limiter = _RateLimit(config.packets_per_second, started)
    output.parent.mkdir(parents=True, exist_ok=True)

    with open(output, "x", encoding="utf-8", newline="\n",
              opener=lambda path, flags: os.open(path, flags, 0o600)) as journal:
        def record(event: str, **fields) -> None:
            journal.write(json.dumps({"event": event, "timestamp_ns": time.time_ns(), **fields},
                                     separators=(",", ":")) + "\n")
            journal.flush()

        with ExitStack() as sockets, selectors.DefaultSelector() as selector:
            frontend = sockets.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            frontend.bind((config.listen, config.listen_port))
            frontend.setblocking(False)
            bound = frontend.getsockname()
            selector.register(frontend, selectors.EVENT_READ)
            upstreams = []
            for _ in range(config.max_client_ports):
                upstream = sockets.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                upstream.connect(target)
                upstream.setblocking(False)
                if target == bound or (bound[0] == "0.0.0.0" and target == (upstream.getsockname()[0], bound[1])):
                    raise ValueError("the relay cannot target its own bound endpoint")
                # No reply destination until a valid request has been forwarded.
                selector.register(upstream, selectors.EVENT_READ)
                upstreams.append(upstream)
            record("session", mode="relay", payloads="unchanged", client=config.client,
                   target=list(target), listen=list(bound), upstream=list(upstreams[0].getsockname()),
                   max_client_ports=config.max_client_ports, duration=config.duration,
                   max_packets=config.max_packets, max_bytes=config.max_bytes,
                   packets_per_second=config.packets_per_second,
                   max_payload=config.max_payload)
            if ready_callback:
                ready_callback(bound)
            try:
                while time.monotonic() < deadline:
                    if stop_event is not None and stop_event.is_set():
                        reason = "stopped"
                        break
                    events = selector.select(min(0.1, max(0.0, deadline - time.monotonic())))
                    for key, _ in events:
                        if time.monotonic() >= deadline:
                            break
                        direction = "client_to_target" if key.fileobj is frontend else "target_to_client"
                        try:
                            payload, source = key.fileobj.recvfrom(UDP_PAYLOAD_LIMIT + 1)
                        except BlockingIOError:
                            continue
                        except OSError as exc:
                            counts["network_errors"] += 1
                            record("network_error", operation="receive", error=str(exc))
                            reason = "network_error"
                            break
                        if direction == "client_to_target":
                            if source[0] != config.client:
                                counts["dropped_wrong_client"] += 1
                                continue
                            if source not in pinned and len(pinned) >= config.max_client_ports:
                                counts["dropped_new_endpoint"] += 1
                                continue
                            destination = target
                        else:
                            upstream = key.fileobj
                            destination = key.data
                            if destination is None:
                                counts["dropped_no_client"] += 1
                                continue
                        if len(payload) > config.max_payload:
                            counts["dropped_oversize"] += 1
                            continue
                        if (direction == "client_to_target" and not pinned
                                and accept_initial is not None and not accept_initial(payload)):
                            counts["dropped_before_discovery"] += 1
                            continue
                        if counts["bytes_forwarded"] + len(payload) > config.max_bytes:
                            reason = "byte_limit"
                            break
                        if not limiter.accepts(time.monotonic()):
                            counts["dropped_rate"] += 1
                            continue
                        try:
                            if direction == "client_to_target":
                                upstream = pinned.get(source) or upstreams[len(pinned)]
                                upstream.send(payload)
                                if source not in pinned:
                                    pinned[source] = upstream
                                    selector.modify(upstream, selectors.EVENT_READ, source)
                                    record("client_pinned", source=list(source), upstream=list(upstream.getsockname()))
                            else:
                                frontend.sendto(payload, destination)
                        except OSError as exc:
                            counts["network_errors"] += 1
                            record("network_error", operation="send", error=str(exc))
                            reason = "network_error"
                            break
                        counts[direction] += 1
                        counts["bytes_forwarded"] += len(payload)
                        record("datagram", direction=direction, source=list(source),
                               destination=list(destination), upstream=list(upstream.getsockname()),
                               payload_b64=base64.b64encode(payload).decode("ascii"))
                        if counts["client_to_target"] + counts["target_to_client"] >= config.max_packets:
                            reason = "packet_limit"
                            break
                        if counts["bytes_forwarded"] >= config.max_bytes:
                            reason = "byte_limit"
                            break
                    if reason in ("network_error", "byte_limit", "packet_limit"):
                        break
            except KeyboardInterrupt:
                reason = "interrupted"
            summary = {"reason": reason, "elapsed_seconds": round(time.monotonic() - started, 3),
                       "client_ports_pinned": len(pinned), **counts}
            record("summary", **summary)
            return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--client", required=True, help="only allowed PS5 LAN IPv4")
    parser.add_argument("--max-client-ports", type=int, default=1, choices=range(1, 5),
                        help="pin up to this many source ports from the same client (default: 1)")
    parser.add_argument("--target", required=True, help="Plutonium host LAN IPv4")
    parser.add_argument("--listen", default="127.0.0.1", help="local bind address; use 0.0.0.0 explicitly for LAN")
    parser.add_argument("--listen-port", type=int, required=True,
                        help="UDP discovery/listening port observed in a capture")
    parser.add_argument("--target-port", type=int, required=True,
                        help="UDP port actually used by the Plutonium host (check net_port)")
    parser.add_argument("--output", required=True, type=Path, help="new JSONL trace file (existing files are refused)")
    parser.add_argument("--duration", type=float, default=120)
    parser.add_argument("--max-packets", type=int, default=2000)
    parser.add_argument("--max-bytes", type=int, default=8 * 1024 * 1024)
    parser.add_argument("--packets-per-second", type=int, default=200)
    parser.add_argument("--max-payload", type=int, default=UDP_PAYLOAD_LIMIT)
    args = parser.parse_args(argv)
    config = RelayConfig(**vars(args))
    try:
        print("Diagnostic UDP relay: payloads unchanged; BO1 crossplay is not implemented.", flush=True)
        summary = run_relay(config, ready_callback=lambda bound: print(
            f"Listening on {bound[0]}:{bound[1]}; client {config.client}; "
            f"target {config.target}:{config.target_port}", flush=True))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"relay: {exc}\n")
    print(json.dumps(summary, sort_keys=True))
    return 1 if summary["reason"] == "network_error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
