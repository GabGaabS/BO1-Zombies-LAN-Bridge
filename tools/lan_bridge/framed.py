#!/usr/bin/env python3
"""Check the observed BO1 console discovery pattern, independently of compat.bridge.

The optional trial forwards one matching live request unmodified to one LAN host.
It never sends data to the console or transmits bytes from a file.
"""

import argparse
import base64
from dataclasses import dataclass
import ipaddress
import json
import socket
import sys
import time

if __package__:
    from . import analyze, compat
else:
    import analyze
    import compat


PORT = 17476
PHASES = ("closed", "menu", "search", "back", "repeat")
INSTRUCTIONS = (
    "Fermer le jeu sur la console.",
    "Ouvrir Zombies et rester hors du menu LAN.",
    "Préparer la recherche LAN. La lancer puis l'actualiser au signal.",
    "Quitter la recherche et revenir au menu Zombies.",
    "Préparer une seconde recherche. La lancer puis l'actualiser au signal.",
)
NS = 1_000_000_000


@dataclass
class Phase:
    matches: int = 0
    other: int = 0
    sample: bytes | None = None

    def observe(self, source_port, payload):
        if (source_port != PORT or len(payload) != len(analyze.FRAMED_GETINFO_PREFIX) + 2
                or not payload.startswith(analyze.FRAMED_GETINFO_PREFIX)
                or (self.sample is not None and payload != self.sample)):
            self.other += 1
            return
        self.sample = payload
        self.matches += 1


def assess(phases):
    issues = []
    for name in PHASES:
        phase = phases[name]
        if phase.other:
            issues.append(name + "_unexpected_traffic")
        if name in ("search", "repeat"):
            if phase.matches < 2:
                issues.append(name + "_insufficient_matches")
        elif phase.matches:
            issues.append(name + "_active")
    reference = phases["search"].sample
    if reference != phases["repeat"].sample:
        issues.append("searches_differ")
    # Never include the reference, addresses or packet fingerprints in the report.
    report = {
        "eligible": not issues, "issues": issues,
        "phases": {name: {"matches": phase.matches, "other": phase.other}
                   for name, phase in phases.items()},
        "compatibility_established": False,
    }
    return report, None if issues else reference


def read_phases(device, paths):
    """Require five complete, ordered captures with the same broadcast filter."""
    if len(paths) != len(PHASES):
        raise ValueError("five captures required")
    host = str(device.ip)
    broadcasts = {str(device.network.broadcast_address), "255.255.255.255"}
    phases = {}
    durations = []
    interface = None
    previous_end = 0
    for name, path in zip(PHASES, paths):
        phase = phases[name] = Phase()
        previous = 0

        def observe(record, _inspected):
            nonlocal previous
            src, sport = record["source"]
            dst, dport = record["destination"]
            if src != host or dst not in broadcasts or record["timestamp_ns"] < previous:
                raise ValueError("inconsistent broadcast or timestamp")
            previous = record["timestamp_ns"]
            if dport == PORT:
                phase.observe(sport, base64.b64decode(record["payload_b64"], validate=True))

        trace = analyze.load_trace(path, on_datagram=observe)
        begin, end = trace.session_ns, trace.summary_ns
        if interface is None:
            interface = trace.capture_interface
        if (trace.session_mode != "capture" or trace.capture_hosts != (host,)
                or not interface or trace.capture_interface != interface
                or trace.broadcast_prefix != device.network.prefixlen
                or not trace.summary or trace.summary.get("stop_reason") != "duration"
                or trace.summary.get("packets") != trace.packets
                or type(begin) is not int or type(end) is not int
                or not previous_end <= begin < end < 2**64
                or (trace.packets and not begin <= trace.first_ns <= trace.last_ns < end)):
            raise ValueError("incomplete or overlapping capture")
        previous_end = end
        durations.append(end - begin)
    if min(durations) < 10 * NS or max(durations) > 120 * NS or max(durations) - min(durations) > NS:
        raise ValueError("use equal capture durations between 10 and 120 seconds")
    return assess(phases)


def announce(seconds):
    print(f"Début de l'écoute ({seconds} s).", file=sys.stderr, flush=True)


def listen(device, seconds):
    """Use a fresh socket per phase so queued packets cannot cross a menu change."""
    host = str(device.ip)
    # On Debian the directed broadcast can be bound directly. Windows UDP
    # listeners instead accept both local unicast and broadcast on this port.
    bind_ip = "0.0.0.0" if sys.platform == "win32" else str(device.network.broadcast_address)
    if device.ip.is_loopback:
        bind_ip = "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind((bind_ip, PORT))
        announce(seconds)
        end = time.monotonic() + seconds
        while (remaining := end - time.monotonic()) > 0:
            receiver.settimeout(remaining)
            try:
                data, peer = receiver.recvfrom(65535)
            except socket.timeout:
                return
            if time.monotonic() >= end:
                return
            if peer[0] == host:
                yield peer[1], data


def guided(device):
    phases = {}
    for name, instruction in zip(PHASES, INSTRUCTIONS):
        print(instruction, "Appuyer sur Entrée quand tout est prêt.", file=sys.stderr, flush=True)
        input()
        phase = phases[name] = Phase()
        for port, data in listen(device, 30):
            phase.observe(port, data)
        print(f"Fin. {phase.matches} correspondances, {phase.other} autres.", file=sys.stderr)
    return assess(phases)


def target_endpoint(device, address, port):
    target = ipaddress.IPv4Address(address)
    if (target not in device.network or target in (device.ip, device.network.network_address,
                                                  device.network.broadcast_address)
            or not 1024 <= port <= 65535 or port == PORT):
        raise ValueError("expected a separate LAN host and its measured T5 port")
    return str(target), port


def trial(device, reference, target):
    """Forward at most one new exact match. Only measure the first host reply."""
    if not reference or analyze.inspect_payload(reference).get("framed_command") != "getinfo":
        raise ValueError("invalid reference")
    target = target_endpoint(device, *target)
    print("Lancer une nouvelle recherche LAN au signal.", file=sys.stderr, flush=True)
    for port, data in listen(device, 30):
        if port != PORT or data != reference:
            return {"stage": "unexpected_live_packet", "sent": 0}
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream:
            upstream.settimeout(2)
            upstream.connect(target)
            upstream.send(data)
            try:
                reply = upstream.recv(65535)
            except socket.timeout:
                return {"stage": "no_reply", "sent": 1}
            except OSError:
                return {"stage": "receive_error", "sent": 1}
            fields = analyze.inspect_payload(reply)
            return {"stage": "udp_reply", "sent": 1, "reply_bytes": len(reply),
                    "info_response": fields.get("command", "").lower() == "inforesponse"}
    return {"stage": "no_live_packet", "sent": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    check = modes.add_parser("check", help="compare five phases without sending anything")
    test = modes.add_parser("trial", help="check the phases and try one new request on a single PC")
    for mode in (check, test):
        mode.add_argument("--ps5", required=True, metavar="IP/PREFIX")
        source = mode.add_mutually_exclusive_group(required=True)
        source.add_argument("--guided", action="store_true", help="five live phases of 30 seconds")
        source.add_argument("--captures", nargs=5, metavar=tuple(s.upper() for s in PHASES))
    test.add_argument("--target", required=True)
    test.add_argument("--target-port", required=True, type=int)
    args = parser.parse_args(argv)
    try:
        device = compat.lan_interface(args.ps5)
        if args.action == "trial":
            target = target_endpoint(device, args.target, args.target_port)
        report, reference = guided(device) if args.guided else read_phases(device, args.captures)
        if args.action == "trial":
            if report["eligible"] and args.guided:
                print("Quitter la recherche, puis appuyer sur Entrée avant le dernier essai.",
                      file=sys.stderr, flush=True)
                input()
            report["trial"] = (trial(device, reference, target) if report["eligible"]
                               else {"stage": "ineligible", "sent": 0})
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "Observation interrompue.\n")
    except (ValueError, OSError):
        parser.error("check the five captures, subnet, target and availability of the UDP port")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
