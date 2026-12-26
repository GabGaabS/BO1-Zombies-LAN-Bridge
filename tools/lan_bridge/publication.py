"""Observe LAN discovery from Debian without publishing a substitute lobby."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
import re
import select
import socket
import sys
import time

if __package__:
    from . import compat, discovery, framed, private_lobby
else:
    import compat
    import discovery
    import framed
    import private_lobby


GAME_PORT = 28960
PARTY_PORT = discovery.PARTY_PORT
PUBLIC_QUERY = re.compile(rb"\xff{4}(getinfo|getstatus)(?: [!-~]{1,64})?(?:\n|\x00)?", re.I)


def describe_reply(data, players, *, party_source=False):
    """Report public structure only. Never return a packet, a label or a session value."""
    framed_reply = data.startswith(discovery.FRAMED_INFO_RESPONSE)
    if framed_reply:
        if not discovery.valid_lan_checksum(data):
            return {"kind": "bad_checksum"}
        data = data[:-2]
    elif not data.startswith(discovery.INFO_RESPONSE):
        return {"kind": "other"}
    try:
        if party_source and not framed_reply:
            data = discovery.INFO_RESPONSE + discovery.party_body(data)
        values = discovery.fields(data, framed=framed_reply)
        kind = "kino"
        if (party_source and not framed_reply
                and all(values.get(key) == value for key, value in discovery.PARTY_PROFILE.items())
                and values.get(b"clients") in (b"1", b"2", b"3", b"4")
                and all(values.get(key) for key in discovery.SESSION)):
            kind = "native_party"
        elif values.get(b"hostname", b"").lower().startswith(b"t5zr-"):
            return {"kind": "diagnostic"}
        info = discovery.describe(data, framed=framed_reply)
    except ValueError:
        return {"kind": "other_listing"}
    protocol = info["protocol"]
    return {
        "kind": kind,
        "envelope": info["envelope"],
        "protocol": protocol if protocol in (discovery.T5_PROTOCOL, discovery.PS5_PROTOCOL) else None,
        "clients": info["clients"],
        "capacity": info["capacity"],
        "matches_occupancy": None if players is None else (info["clients"], info["capacity"]) == (players, 4),
        "session_fields": info["session"]["state"],
        "all_reference_fields": not info["missing_ps5_fields"],
    }


class Publication:
    def __init__(self, console, host, players, *, monitor_party=True):
        if console is not None or players is not None:
            private_lobby.check_players(players)
        self.console = console
        self.host = host
        self.players = players
        self.ports = (framed.PORT, GAME_PORT, PARTY_PORT) if monitor_party else (framed.PORT, GAME_PORT)
        self.native_party = None
        self.counts = Counter()
        self.first = None
        self.last = None
        self.answered = False
        self.example = None
        self.outside = []
        self.paths = Counter()

    def observe(self, now, source, data, destination=framed.PORT, *, limited=False):
        if destination not in self.ports:
            return
        path = ("limited" if limited else "subnet") + "_" + str(destination)
        if source == (self.console, framed.PORT) and destination == framed.PORT:
            if discovery.t5_query(data) is None:
                return
            if not discovery.valid_lan_checksum(data):
                self.counts["invalid_search"] += 1
                return
            self.counts["searches"] += 1
            self.paths["search_" + path] += 1
            if self.first is None:
                self.first = now
            self.last = now
            self.answered = False
            return
        if source[0] != self.host:
            return
        # A local search may originate from an ephemeral socket. It is not a
        # PS5 search, nor a listing, and must never start the pairing clock.
        query = PUBLIC_QUERY.fullmatch(data)
        numbered = data == discovery.PARTY_QUERY
        if numbered or query or discovery.t5_query(data) is not None:
            if numbered:
                kind = "numbered_getinfo"
            elif query:
                kind = "t5" if data == discovery.T5_QUERY else query[1].decode("ascii").lower()
            elif discovery.valid_lan_checksum(data):
                kind = "framed"
            else:
                self.counts["invalid_host_search"] += 1
                return
            self.paths["host_" + kind + "_" + path] += 1
            self.counts["host_search"] += 1
            return
        known_port = source[1] in self.ports
        party_source = known_port and source[1] == PARTY_PORT
        listing = data.startswith((discovery.INFO_RESPONSE, discovery.FRAMED_INFO_RESPONSE))
        if self.console is None and not (party_source and listing):
            # Never mistake a listing for a query. Count other broadcasts without
            # retaining bytes or inferring the program which produced them.
            if not listing:
                kind = "host_other_oob" if data.startswith(discovery.OOB) else "host_unclassified"
                self.counts[kind] += 1
                self.paths[kind + "_" + path] += 1
            return
        if not known_port:
            self.counts["host_other_port"] += 1
            if not listing:
                return
        reply = describe_reply(data, self.players, party_source=party_source)
        if reply["kind"] == "native_party":
            # Even during a PlayStation search this is only evidence of PC publication.
            self.native_party = reply
            self.counts["native_party"] += 1
            self.paths["native_party_" + path] += 1
            return
        if reply["kind"] != "kino":
            self.counts[reply["kind"]] += 1
            return
        if self.console is None:
            return
        self.paths["kino_" + path] += 1
        # A spontaneous or PC-only listing may describe an earlier occupancy.
        # Never use it to qualify a subsequent search from the console.
        pc_channel = party_source or destination != framed.PORT
        if (not known_port or pc_channel or self.last is None
                or not 0 <= now - self.last < discovery.WINDOW_SECONDS):
            self.counts["unpaired"] += 1
            reason = ("unknown_source_port" if not known_port else "pc_channel" if pc_channel
                      else "before_search" if self.last is None else "outside_window")
            sample = {"reason": reason, "path": path, "listing": reply}
            if len(self.outside) >= 8:
                self.counts["omitted_samples"] += 1
            elif not self.outside or sample != self.outside[-1]:
                self.outside.append(sample)
            return
        self.answered = True
        self.counts["paired"] += 1
        if self.example is None:
            self.example = reply
        elif self.example != reply:
            self.counts["differing_replies"] += 1

    def report(self, now, *, limited=False):
        extra = {"native_party": self.native_party} if self.native_party is not None else {}
        if self.console is None:
            if self.counts["host_search"]:
                status = "pc_search_observed"
            elif self.native_party is not None:
                status = "pc_party_observed"
            elif self.counts:
                status = "unclassified_pc_broadcast"
            else:
                status = "no_pc_search_observed"
            return {"status": "traffic_limit" if limited else status,
                    "counts": dict(self.counts), "paths": dict(self.paths), **extra}
        if limited:
            status = "traffic_limit"
        elif self.counts["diagnostic"]:
            status = "diagnostic_present"
        elif not self.counts["searches"]:
            status = "no_valid_search"
        elif self.counts["differing_replies"]:
            status = "mixed_replies"
        elif not self.answered and now - self.last < discovery.WINDOW_SECONDS:
            status = "incomplete"
        elif self.example is not None:
            status = "kino_reply_observed"
        elif any(self.counts[k] for k in ("other", "other_listing", "unpaired", "bad_checksum",
                                          "host_other_port", "host_search", "invalid_host_search", "native_party")):
            status = "no_matching_listing"
        else:
            status = "no_host_broadcast_observed"
        matched = status == "kino_reply_observed"
        return {"status": status, "counts": dict(self.counts), "paths": dict(self.paths), **extra,
                "outside_search": self.outside, "latest_search_answered": self.answered,
                "listing": self.example if matched else None,
                "latest_reference_shape": (matched and self.answered
                    and self.example["envelope"] == "framed"
                    and self.example["protocol"] == discovery.PS5_PROTOCOL
                    and self.example["matches_occupancy"] and self.example["all_reference_fields"])}


def listen(device, pc, players, *, formation=False, control=None, monitor_party=True):
    pc_only = players is None
    observation = Publication(None if pc_only else str(device.ip), pc, players, monitor_party=monitor_party)
    with ExitStack() as stack:
        # Bind the broadcast destinations individually on Linux. No unicast or session socket.
        receivers = {}
        for address in (str(device.network.broadcast_address), "255.255.255.255"):
            for port in observation.ports:
                receiver = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                receiver.bind((address, port))
                receivers[receiver] = (port, address == "255.255.255.255")
        # ssh -T can leave the remote process alive after the launcher closes.
        # Between CHECK handshakes the control pipe must stay open and silent.
        readers = list(receivers)
        if control is not None:
            readers.append(control)
        private_lobby.notify_ready()
        deadline = time.monotonic() + (40 if pc_only else 180 if formation else 90)
        for _ in range(512):
            now = time.monotonic()
            if observation.first is not None:
                deadline = min(observation.first + 25, observation.last + 10)
            if now >= deadline:
                break
            ready, _, _ = select.select(readers, [], [], deadline - now)
            if control is not None and control in ready:
                raise EOFError("publication control closed or interrupted")
            if not ready:
                break
            receiver = ready[0]
            data, peer = receiver.recvfrom(1025)
            now = time.monotonic()
            if now >= deadline:
                break
            port, limited = receivers[receiver]
            observation.observe(now, peer, data, port, limited=limited)
        else:
            return observation.report(time.monotonic(), limited=True)
    return observation.report(time.monotonic())


def query_host(pc, bridge, players):
    # A separate socket and time window keep this reply out of the passive result.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind((bridge, 0))
        probe.settimeout(discovery.WINDOW_SECONDS)
        probe.connect((pc, GAME_PORT))
        try:
            probe.send(discovery.T5_QUERY)
            data = probe.recv(1025)
        except TimeoutError:
            return {"kind": "timeout"}
        except ConnectionRefusedError:
            return {"kind": "port_unreachable"}
        return describe_reply(data, players)


def observe_pc(interface):
    """Observe public requests from the SSH client only, with no console or lobby."""
    device = compat.lan_interface(str(interface))
    pc, _ = private_lobby.ssh_endpoints(device.network, str(device.ip))
    private_lobby.verify_client()
    return {"mode": "pc_search", "broadcast": listen(device, pc, None, control=sys.stdin),
            "compatibility_established": False}


def run(device, local, players, ask_host=False, *, formation=False):
    private_lobby.check_players(players)
    if formation and (players != 2 or ask_host):
        raise ValueError("formation is passive and targets two PC players")
    pc, bridge = private_lobby.ssh_route(device, local)
    private_lobby.verify_client()
    broadcast = listen(device, pc, players, formation=formation, control=sys.stdin, monitor_party=not ask_host)
    result = {"mode": "publication", "clients": players, "broadcast": broadcast,
              "formation": formation, "compatibility_established": False}
    if ask_host and broadcast["status"] not in ("traffic_limit", "diagnostic_present", "incomplete"):
        private_lobby.verify_client()
        result["host_query"] = query_host(pc, bridge, players)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--ps5", type=compat.lan_interface)
    target.add_argument("--pc-search", type=compat.lan_interface)
    parser.add_argument("--local")
    parser.add_argument("--players", type=int, choices=(1, 2, 3))
    parser.add_argument("--query-host", action="store_true")
    parser.add_argument("--formation", action="store_true")
    args = parser.parse_args()
    try:
        if args.pc_search:
            if args.local is not None or args.players is not None or args.query_host or args.formation:
                parser.error("--pc-search is passive and runs alone")
            result = observe_pc(args.pc_search)
        else:
            if not args.local or args.players is None:
                parser.error("--ps5 requires --local and --players")
            result = run(args.ps5, args.local, args.players, args.query_host, formation=args.formation)
        print(json.dumps(result), flush=True)
    except (ValueError, EOFError, OSError):
        sys.exit("Contrôle de publication indisponible.")
