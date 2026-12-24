#!/usr/bin/env python3
"""Offline BO1 discovery correlation. No network access, joins or packet replay."""

import argparse
import base64
from collections import Counter
import ipaddress
import json
from pathlib import Path

if __package__:
    from . import analyze, compat, discovery, framed, kino, lobby, party_codec, party_link
else:
    import analyze
    import compat
    import discovery
    import framed
    import kino
    import lobby
    import party_codec
    import party_link


# Diagnostic window, not a timeout specified by the game. "xxx" is constant
# across searches, so even a matching route and time are only evidence of order.
WINDOW_NS = discovery.WINDOW_SECONDS * 1_000_000_000
SELECTION_NS = lobby.SELECTION_SECONDS * 1_000_000_000


def differences(pc, ps5):
    """Compare two observed listings, never a listing and an assumed peer."""
    if pc is None or ps5 is None:
        return None
    known = pc["protocol"] is not None and ps5["protocol"] is not None
    return {
        "same_protocol_number": pc["protocol"] == ps5["protocol"] if known else None,
        "same_capacity": pc["capacity"] == ps5["capacity"],
        "same_clients": pc["clients"] == ps5["clients"],
        "fields_only_on_ps5": sorted(set(pc["missing_ps5_fields"]) - set(ps5["missing_ps5_fields"])),
    }


class Exchange:
    """Track one direction of discovery, with at most one outstanding search."""

    def __init__(self):
        self.pending = None
        self.checked_query = False
        self.counts = Counter()
        self.last_listing = None
        self.listed_at = None
        self.followups = Counter()
        self.offered_at = None
        self.request_at = None
        self.settings = None

    def expire(self, now):
        if self.request_at is not None and now - self.request_at >= WINDOW_NS:
            self.counts["settings_timeout"] += 1
            self.request_at = None
        if self.pending is not None and now - self.pending >= WINDOW_NS:
            self.counts["expired"] += 1
            self.pending = None

    def search(self, now, *, checked=False):
        self.expire(now)
        if self.pending is not None:
            self.counts["superseded"] += 1
        self.pending = now
        self.checked_query = checked
        self.counts["queries"] += 1
        self.last_listing = self.listed_at = None

    def followup(self, now, data):
        self.expire(now)
        recent = self.offered_at is not None and now - self.offered_at < SELECTION_NS
        if data == lobby.REQUEST and recent and self.request_at is None:
            self.request_at = now
            self.settings = None
            self.counts["direct_requests_after_listing"] += 1
        if data == lobby.DISCONNECT:
            self.offered_at = self.request_at = None
        if self.listed_at is None or now - self.listed_at >= WINDOW_NS:
            return False
        self.followups[discovery.followup_kind(data)] += 1
        return True

    def reply(self, now, data, *, broadcast=False):
        self.expire(now)
        # Broadcast replies have no destination identifying the requester.
        # Only correlate a checked pair in the same window and direction.
        if broadcast and (self.pending is None or not self.checked_query):
            return
        if data.startswith(lobby.RESPONSE):
            shape = lobby.settings_shape(data)
            if self.request_at is None or shape is None:
                self.counts["unmatched_settings"] += 1
            else:
                self.settings = shape
                self.request_at = None
                self.counts["settings_replies"] += 1
            return
        if data == lobby.DISCONNECT and self.request_at is not None:
            self.counts["settings_disconnects"] += 1
            self.request_at = self.offered_at = None
            return
        if self.pending is None:
            self.counts["unpaired"] += 1
            return
        if data == discovery.OOB + b"disconnect":
            self.pending = None
            self.offered_at = None
            self.counts["disconnects"] += 1
            return
        framed_reply = data.startswith(discovery.FRAMED_INFO_RESPONSE)
        checked = framed_reply and discovery.valid_lan_checksum(data)
        if broadcast and not checked:
            self.counts["invalid_broadcast_checksum"] += 1
            return
        # Legacy unicast probes include unsummed frames. Strip the two bytes
        # only when verified, before splitting fields on backslashes.
        if checked:
            data = data[:-2]
        try:
            if framed_reply and not broadcast and kino.is_test_host(discovery.fields(data, framed=True)):
                # Only this legacy unicast trial lacks the challenge and protocol.
                direct = discovery.INFO_RESPONSE + data[len(discovery.FRAMED_INFO_RESPONSE):]
                self.last_listing = discovery.describe(direct, framed=False)
                self.last_listing.update(envelope="framed", experimental_variant="framed_t5")
            else:
                self.last_listing = discovery.describe(data, framed=framed_reply)
        except ValueError:
            self.counts["invalid"] += 1
            return
        if checked:
            self.last_listing.update(route="broadcast" if broadcast else "unicast",
                                     lan_checksum_verified=True, reception_confirmed=False)
        self.pending = None
        self.listed_at = self.offered_at = now
        self.counts["listings"] += 1

    def report(self):
        return {"counts": dict(self.counts), "followups": dict(self.followups),
                "waiting": self.pending is not None,
                "waiting_for_settings": self.request_at is not None,
                "last_settings_shape": self.settings,
                "last_search_listing": self.last_listing}


class Observation:
    def __init__(self, console, pc):
        if pc not in console.network or pc in (
                console.ip, console.network.network_address, console.network.broadcast_address):
            raise ValueError("expected separate devices on the same subnet")
        self.hosts = {str(console.ip): "ps5", str(pc): "pc"}
        self.broadcasts = {str(console.network.broadcast_address), "255.255.255.255"}
        self.responses = {"pc": Exchange(), "ps5": Exchange()}
        self.last_ns = None

    def observe(self, now, source, destination, data):
        if self.last_ns is not None and now < self.last_ns:
            raise ValueError("non-monotonic capture")
        self.last_ns = now
        src, sport = source
        dst, dport = destination
        if sport != framed.PORT or dport != framed.PORT or src not in self.hosts:
            return
        sender = self.hosts[src]
        peer = "ps5" if sender == "pc" else "pc"
        if discovery.t5_query(data) is not None:
            if dst in self.broadcasts or self.hosts.get(dst) == peer:
                self.responses[peer].followup(now, data)
                self.responses[peer].search(now, checked=discovery.valid_lan_checksum(data))
        elif dst in self.broadcasts and data.startswith(discovery.FRAMED_INFO_RESPONSE):
            self.responses[sender].reply(now, data, broadcast=True)
        elif self.hosts.get(dst) == peer:
            if (data.startswith((discovery.INFO_RESPONSE, discovery.FRAMED_INFO_RESPONSE))
                    or lobby.settings_shape(data) is not None):
                self.responses[sender].reply(now, data)
            elif data == lobby.DISCONNECT and self.responses[sender].request_at is not None:
                self.responses[sender].reply(now, data)
            else:
                # A query initiator may send a disconnect after receiving a
                # listing. Don't also attribute it to the reverse experiment.
                tracked = self.responses[peer].followup(now, data)
                if not tracked and data == discovery.OOB + b"disconnect":
                    self.responses[sender].reply(now, data)

    def report(self, end):
        for exchange in self.responses.values():
            exchange.expire(end)
        return {"by_responder": {k: v.report() for k, v in self.responses.items()},
                "comparison": differences(self.responses["pc"].last_listing,
                                          self.responses["ps5"].last_listing),
                "window_ms": WINDOW_NS // 1_000_000,
                "compatibility_established": False}


def read_capture(path, console, pc):
    observed = Observation(console, pc)

    def accept(header, record, payload):
        source, destination = record["source"], record["destination"]
        hosts = header.capture_hosts
        if not hosts or (source[0] not in hosts and destination[0] not in hosts):
            raise ValueError("packet outside the capture filter")
        if header.broadcast_prefix is not None and (
                source[0] not in hosts or destination[0] not in observed.broadcasts):
            raise ValueError("packet outside the broadcast filter")
        observed.observe(record["timestamp_ns"], source, destination, payload)

    trace = analyze.load_trace(path, on_payload=accept)
    if (trace.session_mode != "capture" or not trace.summary
            or trace.summary.get("packets") != trace.packets
            or trace.summary.get("frames_examined", trace.packets) < trace.packets
            or trace.summary.get("stop_reason") != "duration"
            or type(trace.session_ns) is not int or type(trace.summary_ns) is not int
            or not 0 <= trace.session_ns < trace.summary_ns < 2**64
            or (trace.packets and not trace.session_ns <= trace.first_ns <= trace.last_ns <= trace.summary_ns)
            or not set(trace.capture_hosts or ()).intersection(observed.hosts)
            or trace.broadcast_prefix not in (None, console.network.prefixlen)):
        raise ValueError("expected a complete, ordered capture")
    result = observed.report(trace.summary_ns)
    result["input"] = "capture"
    result["broadcast_only"] = trace.broadcast_prefix is not None
    return result


def compare_captures(trial, reference):
    """Keep the two experiments independent even if their clocks overlap."""
    host = trial["by_responder"]["pc"]
    control = reference["by_responder"]["ps5"]
    return {
        "input": "separate_captures",
        "pc_trial": host, "ps5_control": control,
        "pc_trial_broadcast_only": trial["broadcast_only"],
        "ps5_control_broadcast_only": reference["broadcast_only"],
        "comparison": differences(host["last_search_listing"], control["last_search_listing"]),
        "window_ms": WINDOW_NS // 1_000_000,
        "compatibility_established": False,
    }


def demo():
    """Exercise the actual translation with synthetic data and a non-secret reference."""
    host = {**kino.PUBLIC_KINO, b"clients": b"1"}
    reply = discovery.INFO_RESPONSE + b"\\".join(part for pair in host.items() for part in pair)
    query = discovery.FRAMED_GETINFO_PREFIX + b"??"
    public = kino.public_listing(reply, discovery.T5_PROTOCOL)
    console = compat.lan_interface("192.168.10.2/24")
    pc = ipaddress.IPv4Address("192.168.10.3")
    observed = Observation(console, pc)
    c, p = (str(console.ip), framed.PORT), (str(pc), framed.PORT)
    broadcast = str(console.network.broadcast_address), framed.PORT
    observed.observe(0, c, broadcast, query)
    observed.observe(10_000_000, p, c, public)
    # Separate reverse-direction control. The placeholders below are deliberate
    # non-values, not a reconstruction of any actual console's session.
    example = (discovery.FRAMED_INFO_RESPONSE
               + b"challenge\\xxx\\protocol\\3145\\hostname\\EXAMPLE\\mapname\\zombie_theater"
                 b"\\clients\\1\\com_maxclients\\4\\gametype\\zom\\hw\\10"
                 b"\\seckey\\[omitted]\\secid\\[omitted]\\hostaddr\\[omitted]")
    observed.observe(3_000_000_000, p, broadcast, query)
    observed.observe(3_010_000_000, c, p, example)
    result = observed.report(3_020_000_000)
    # Separate from both discovery examples: using a direct T5 request here
    # is a test of the route, never evidence that a PS5 sent this command.
    route = lobby.Window(0, reply, public)
    for now, side, packet in (
            (0, "client", query), (0.01, "server", reply),
            (12, "client", lobby.REQUEST), (12.01, "server", reply),
            (12.02, "server", lobby.RESPONSE + b' "zombie_theater" "zom"')):
        route.receive(now, side, packet)
    result["hypothetical_direct_t5_request"] = route.report()
    result.update(input="synthetic", t5_query_bytes=len(discovery.t5_query(query)),
                  pc_direct_bytes=len(reply),
                  pc_direct=discovery.describe(reply, framed=False, log_protocol=discovery.T5_PROTOCOL),
                  pc_listing_bytes=len(public), ps5_reference_protocol=discovery.PS5_PROTOCOL)
    return result


def party_demo():
    """Run the actual pregame codecs in memory. Stop at the opaque handoff."""
    host = ipaddress.IPv4Address("10.0.2.8")
    client = ("10.0.2.7", 3074)
    endpoint = (str(host), 51000)
    query = bytes.fromhex("0004 ffffffff 32676574696e666f 20 787878 ff55")
    native = party_codec.to_pc_query(query)
    if native != discovery.PARTY_QUERY:
        raise ValueError("unexpected party query")

    port = (3074).to_bytes(2, "little")
    route = host.packed + port + bytes(12) + b"\x7f\0\0\1" + port + b"\1"
    # Literal placeholders stay inside this simulation. Nothing is serialized to disk.
    fields = {**discovery.PARTY_PROFILE, b"clients": b"1", b"hw": b"1",
              b"hostaddr": base64.b64encode(route), b"secid": b"Aa" * 8, b"seckey": b"Bb" * 16}
    pc = discovery.INFO_RESPONSE + b"\\".join(x for pair in fields.items() for x in pair)
    reply = party_codec.to_console_listing(pc, *endpoint)
    info = discovery.describe(reply[:-2], framed=True)
    dest = base64.b64decode(reply[:-2].split(b"\\hostaddr\\")[-1], validate=True)
    if (not discovery.valid_lan_checksum(reply) or info["missing_ps5_fields"]
            or dest[:6] != host.packed + endpoint[1].to_bytes(2, "little") or dest[:6] != dest[-7:-1]):
        raise ValueError("invalid console listing")

    link = party_link.PartyLink(client, endpoint)
    check = b"\x0d\x02\0" + bytes(14) + ipaddress.IPv4Address(client[0]).packed + port + dest[:6]
    action, answer = link.receive(check, client, 0)
    if action != "address" or answer != b"\x0c" + check[1:]:
        raise ValueError("invalid address check")
    link.sent_address(0)
    sample = b"\x01\x02" + bytes(14)
    action, request = link.receive(sample, client, 1)
    if action != "session" or request != sample:
        raise ValueError("unexpected handoff")
    return {
        "input": "synthetic", "network_used": False,
        "query_bytes": {"console": len(query), "pc": len(native)},
        "discovery_versions": {"pc": discovery.T5_PROTOCOL, "console": info["protocol"]},
        "console_listing_bytes": len(reply), "route_bytes": {"pc": len(route), "console": len(dest)},
        "address_check_bytes": len(answer), "opaque_request_bytes": len(request),
        "last_step": "ready_for_game_transport", "session_translated": False,
        "compatibility_established": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="simulate an occupied test host")
    source.add_argument("--party-demo", action="store_true", help="check the pregame bridge offline")
    source.add_argument("--trace", type=Path, help="existing private capture JSONL")
    parser.add_argument("--reference", type=Path, help="separate control capture with the PS5 hosting")
    parser.add_argument("--ps5", metavar="IP/PREFIX")
    parser.add_argument("--pc", metavar="IP")
    args = parser.parse_args(argv)
    if (not args.trace and (args.pc or args.ps5 or args.reference)) or (args.trace and not (args.pc and args.ps5)):
        parser.error("use a demo alone or --trace with --ps5 and --pc, optionally --reference")
    try:
        if args.party_demo:
            report = party_demo()
        elif args.demo:
            report = demo()
        else:
            console, pc = compat.lan_interface(args.ps5), ipaddress.IPv4Address(args.pc)
            report = read_capture(args.trace, console, pc)
            if args.reference:
                report = compare_captures(report, read_capture(args.reference, console, pc))
    except (ValueError, OSError):
        parser.error("check the capture, timestamps, counters and selected endpoints")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
