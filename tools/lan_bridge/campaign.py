#!/usr/bin/env python3
"""Guided Kino controls. Simulation requires neither devices nor saved traffic."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

if __package__:
    from . import compat, discovery, framed, kino, lobby, route_preview
else:
    import compat
    import discovery
    import framed
    import kino
    import lobby
    import route_preview


ROOT = Path(__file__).resolve().parents[2]
SCREEN = {"v": "visible", "n": "empty", "e": "error", "i": "uncertain"}
LABELS = {
    "framed_public": "annonce traduite précédente",
    "direct_public": "mêmes champs, en-tête PC",
    "direct_t5": "réponse PC intacte",
    "framed_t5": "champs PC, en-tête console",
    "framed_full": "annonce traduite avec les quatre champs PC supplémentaires",
}


def say(message):
    print(message, file=sys.stderr, flush=True)


def choose(message, choices):
    while True:
        say(message + " [q = terminer]")
        answer = input().strip().lower()
        if answer == "q":
            raise EOFError
        if answer in choices:
            return answer


def pc_probe(query):
    """Only ask the temporary loopback server about discovery or map settings."""
    if query not in (discovery.FRAMED_GETINFO_PREFIX[2:], lobby.REQUEST):
        raise ValueError("unexpected control")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(discovery.WINDOW_SECONDS)
            sock.connect(lobby.SERVER)
            sock.send(query)
            reply = sock.recv(65535)
    except socket.timeout:
        return {"result": "timeout"}
    except OSError:
        return {"result": "network_error"}
    if reply == lobby.DISCONNECT:
        kind = "disconnect"
    elif reply.startswith(discovery.INFO_RESPONSE):
        kind = "direct_info"
    elif reply.startswith(discovery.FRAMED_INFO_RESPONSE):
        kind = "framed_info"
    elif reply == lobby.RESPONSE or reply.startswith(tuple(lobby.RESPONSE + c for c in (b" ", b"\n", b"\0"))):
        kind = lobby.settings_format(reply) or "unexpected_settings"
    else:
        kind = "other"
    return {"result": kind, "bytes": len(reply)}


def controls(data, protocol):
    # Validate the test server before sending any further request.
    kino.public_listing(data, protocol)
    return {"clients": int(kino.parse_t5(data)[b"clients"]), "getinfo_bytes": len(data),
            "numbered_getinfo": pc_probe(discovery.FRAMED_GETINFO_PREFIX[2:]),
            "settings": pc_probe(lobby.REQUEST)}


def trial_summary(result):
    counts = result["counts"]
    row = {key: counts.get(key, 0) for key in (
        "searches", "listings", "same_ip_other_port", "unknown_framed_messages",
        "other_client_messages", "request_during_preview", "direct_requests",
        "request_without_recent_listing", "unexpected_replies", "client_transport",
        "server_transport", "blocked_commands")}
    row.update(stop=result["stop_reason"], phase=result["phase"], settings=result["settings_shape"])
    if result["phase"] == "transport":
        occupancy = result["occupancy"]
        row.update(peak=occupancy["peak_observed"], samples=occupancy["samples"],
                   sampling_error=occupancy["error"], final=result.get("clients_at_end"))
    return row


def silent_control(device):
    row = {"variant": "silent", "searches": 0, "same_ip_other_port": 0, "listings": 0}
    for port, data in framed.listen(device, lobby.SEARCH_WAIT_SECONDS):
        if port != framed.PORT:
            row["same_ip_other_port"] += 1
        elif discovery.t5_query(data) is not None:
            row["searches"] += 1
            if row["searches"] >= 4:
                break
    return row


def reference_summary(data):
    """Compare field names and order. Opaque native session values stay private."""
    if not data.startswith(discovery.FRAMED_INFO_RESPONSE):
        return {"result": "unexpected_envelope"}
    try:
        fields = discovery.fields(data, framed=True)
        kino_info = discovery.describe(data, framed=True)
    except ValueError:
        return {"result": "unrecognized_listing", "bytes": len(data)}
    if (kino_info["clients"], kino_info["capacity"]) != (1, 4):
        return {"result": "unexpected_occupancy"}
    public = (b"challenge", b"protocol", *discovery.SHARED)
    protocol = kino_info["protocol"]
    return {"result": "kino_reference", "bytes": len(data),
            "protocol": protocol if protocol in (discovery.T5_PROTOCOL, discovery.PS5_PROTOCOL) else "other",
            "public_order_matches": tuple(k for k in fields if k in public) == public,
            "hw_present": bool(fields.get(b"hw")), "session": kino_info["session"],
            "unknown_field_count": len(set(fields) - discovery.PS5_FIELDS)}


def native_reference(device):
    """One explicitly selected native control, limited to this private LAN."""
    peer = kino.check_route(device)
    if device.network.prefixlen < 24:
        return {"result": "subnet_too_large"}
    choose("PS5 hors LAN. Entrée puis, au signal, ouvre la recherche et actualise deux fois.", ("",))
    sample = None
    matches = 0
    started = time.monotonic()
    for port, data in framed.listen(device, lobby.SEARCH_WAIT_SECONDS):
        if (port != framed.PORT or discovery.t5_query(data) is None
                or (sample is not None and data != sample)):
            return {"result": "inconsistent_search"}
        sample = data
        matches += 1
    if matches < 2:
        return {"result": "insufficient_searches"}
    choose("Sur PS5, crée un salon LAN Kino à 1/4 sans lancer. o = diffuser la recherche une fois sur ce LAN.",
           ("o",))
    if time.monotonic() - started >= 90:
        return {"result": "expired_search"}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(peer)
        local = route.getsockname()[0]
    if local == peer[0] or ipaddress.IPv4Address(local) not in device.network:
        return {"result": "route_changed"}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as source:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            source.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        source.bind((local, framed.PORT))
        source.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        source.sendto(sample, (str(device.network.broadcast_address), framed.PORT))
        deadline = time.monotonic() + discovery.WINDOW_SECONDS
        for _ in range(32):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            source.settimeout(remaining)
            try:
                data, address = source.recvfrom(65535)
            except socket.timeout:
                break
            if address == peer and time.monotonic() < deadline:
                return reference_summary(data)
    return {"result": "no_native_reply"}


def measure(device, reference, name, listing):
    if name == "silent":
        return silent_control(device)
    result = lobby.run(reference, listing, device, preview=True)
    return {"variant": name, "bytes": len(listing), **trial_summary(result)}


def observe_screen():
    return SCREEN[choose("T5ZR-local-test sur la PS5 ? v = visible, n = absent, e = erreur, i = incertain.", SCREEN)]


def try_join(report, device, reference, protocol, variant):
    say("Attends le signal, actualise puis sélectionne uniquement T5ZR-local-test. Durée maximale 120 s.")
    if kino.fetch() != reference:
        return "host_changed"
    result = kino.run_window(device, reference, protocol, variant=variant)
    return record_join(report, variant, result)


def record_join(report, variant, result):
    row = trial_summary(result)
    if variant == "console_lan":
        for key in ("ignored_searches", "limited_searches", "while_pending",
                    "other_arrivals", "checked_other", "first_other_bytes"):
            row[key] = result["counts"].get(key, 0)
    report["join"] = {"variant": variant, **row}
    selection = choose("Résultat sur la PS5 ? a = entrée, c = chargement, e = erreur, n = rien, i = incertain.",
                       ("a", "c", "e", "n", "i"))
    report["join"]["screen"] = {"a": "entered", "c": "loading", "e": "error",
                                 "n": "nothing", "i": "uncertain"}[selection]
    if row["stop"] == "host_changed" or row.get("sampling_error") == "host_changed":
        return "host_changed"
    if row["phase"] != "transport":
        return "no_direct_transport"
    if row["peak"] == 2 or row["final"] == 2:
        return "two_seats_observed"
    if row["sampling_error"] or row["peak"] is None:
        return "incomplete_occupancy"
    return "transport_only"


def route_summary(result):
    """Keep only closed categories, counters and timings. Never include an endpoint."""
    if result["stop"] not in ("duration", "no_query", "packet_limit", "network_error",
                              "upstream_timeout", "host_changed", "expired_query"):
        raise ValueError("unexpected route result")
    row = {"stop": result["stop"], "server_protocol": discovery.T5_PROTOCOL,
           "discovery_protocol": discovery.PS5_PROTOCOL, "checksum": True, "delay_ms": 100}
    for key in ("bytes", "searches", "listings", "first_search_ms", "coalesced_searches",
                "limited_searches", "invalid_search_checksum", "same_ip_other_port",
                "other_client_messages", "request_during_preview", "endpoint_packets",
                "first_size", "from_game_port", "address_requests", "address_replies",
                "address_mismatch", "after_reply", "next_size", "association_request"):
        if type(result.get(key)) in (int, bool):
            row[key] = result[key]
    for key in ("reply_ms", "last_search_to_send_ms"):
        row[key] = [value for value in result.get(key, []) if type(value) is int][:lobby.PREVIEW_LIMIT]
    return row


def console_trial(report, log, device):
    choose("PS5 hors de la liste LAN. Entrée autorise jusqu’à trois annonces visibles sur tout "
           "le réseau local. Le serveur reste en 3141 et la découverte utilise 3145. "
           "Au signal, ouvre la liste et actualise deux fois sans rejoindre.", ("",))
    result = route_preview.preview(device, log, broadcast=True, delay_ms=100,
                                   console_discovery=True, checksum=True)
    row = {"variant": "console_lan", **route_summary(result)}
    report["trials"].append(row)
    say(f"Recherches reconnues {row['searches']}, annonces envoyées {row['listings']}.")
    row["screen"] = observe_screen()
    if row["stop"] == "host_changed":
        return "host_changed"
    if row["stop"] in ("network_error", "upstream_timeout"):
        return "check_host_or_network"
    if not row["listings"] and row["screen"] == "visible":
        return "visible_without_reply"
    if not row["listings"] or row["stop"] != "duration":
        return "inconclusive"
    if row["screen"] != "visible":
        return {"empty": "console_empty", "error": "screen_errors", "uncertain": "inconclusive"}[row["screen"]]
    action = choose("Quitte la liste. Une nouvelle recherche rediffusera jusqu’à trois annonces sur le LAN. "
                    "j = essayer le relais de jeu pendant 120 s maximum, "
                    "a = diffuser aussi l’adresse IPv4 privée du PC et un port temporaire sur tout le LAN "
                    "pour un contrôle en réception seule, "
                    "r = même diffusion avec confirmation de l’adresse du relais à la PS5, "
                    "f = finir.", ("j", "a", "r", "f"))
    if action == "f":
        return "visible_only"
    say("Au signal, ouvre la liste LAN et sélectionne uniquement T5ZR-local-test.")
    if action == "j":
        return record_join(report, "console_lan", route_preview.join(device, log))
    result = (route_preview.endpoint_control(device, log, acknowledge=True)
              if action == "r" else route_preview.endpoint_control(device, log))
    endpoint = route_summary(result)
    report["endpoint_control"] = endpoint
    if endpoint["stop"] == "host_changed":
        return "host_changed"
    if endpoint["stop"] in ("network_error", "upstream_timeout"):
        return "check_host_or_network"
    if endpoint["stop"] != "duration" or not endpoint["listings"]:
        return "inconclusive"
    return "endpoint_measured"


def lan_trials(report, device, reference, protocol):
    variants = kino.listing_variants(reference, protocol)
    if kino.parse_t5(reference)[b"clients"] != b"1":
        raise ValueError("expected an occupied host")
    kino.check_route(device)
    for name, listing in {"silent": None, **variants}.items():
        label = "témoin sans réponse" if name == "silent" else LABELS[name]
        for attempt in range(2):
            choose(f"{label}. Quitte la liste LAN. Entrée quand tu es prêt, puis ouvre-la au signal sans rejoindre.",
                   ("",))
            if kino.fetch() != reference:
                return "host_changed"
            row = measure(device, reference, name, listing)
            report["trials"].append(row)
            say(f"Recherches reconnues {row['searches']}, annonces envoyées {row['listings']}.")
            row["screen"] = observe_screen()
            if row.get("stop") == "host_changed":
                return "host_changed"
            if not row["listings"] and row["screen"] == "visible":
                return "visible_without_reply"
            measured = (row["searches"] > 0 if name == "silent" else
                        row["listings"] > 0 and row["stop"] == "duration")
            if measured and row["screen"] in ("visible", "empty"):
                break
            if measured and name != "silent" and row["screen"] == "error":
                break
            if attempt or choose("Essai non concluant. r = refaire, f = finir.", ("r", "f")) == "f":
                return "inconclusive"
        if row["screen"] == "visible":
            say("Salon signalé visible. Un autre format pourrait rester en cache à la même adresse.")
            if choose("Quitte la liste. j = relayer les échanges de jeu avec cette console sur une "
                      "nouvelle recherche (120 s maximum), f = finir.",
                      ("j", "f")) == "j":
                return try_join(report, device, reference, protocol, name)
            return "visible_only"
    if any(row.get("screen") == "error" for row in report["trials"]):
        return "screen_errors"
    return "all_empty"


def live(report, log, device, *, console_lan=False):
    if console_lan and (device is None or device.ip.is_loopback or not 24 <= device.network.prefixlen <= 30):
        raise ValueError("expected a LAN console on /24 to /30")
    protocol = kino.log_protocol(log)
    if protocol != discovery.T5_PROTOCOL:
        return "unexpected_protocol"
    initial = kino.fetch()
    report["pc"] = controls(initial, protocol)
    say("Contrôle local terminé. Format des paramètres reçu « " + report["pc"]["settings"]["result"] + " ».")
    if device is None and report["pc"]["clients"] == 0:
        mode = choose("Client PC uniquement. r = passer par le relais, d = connexion directe, f = finir.",
                      ("r", "d", "f"))
        if mode == "f":
            return "pc_only"
        if mode == "r":
            report["local_control"] = trial_summary(kino.run_window(None, initial, protocol))
            return "pc_relay_measured"
    reference = kino.wait_for_player(initial)
    report["occupied"] = controls(reference, protocol)
    if console_lan and report["occupied"]["clients"] != 1:
        return "host_changed"
    say("Le serveur de test indique 1/4 sur Kino.")
    if device is None:
        return "pc_direct_measured"
    if console_lan:
        return console_trial(report, log, device)
    result = lan_trials(report, device, reference, protocol)
    if result in ("all_empty", "screen_errors"):
        report["outcome"] = result
        option = choose("Aucun salon. Entrée = finir. r = contrôle PS5 hôte facultatif, avec une seule "
                        "diffusion locale de la recherche de 20 octets, visible sur ton réseau.", ("", "r"))
        if option == "r":
            try:
                report["native_control"] = native_reference(device)
            except (OSError, ValueError):
                report["native_control"] = {"result": "control_unavailable"}
    return result


def demo():
    fields = {**kino.PUBLIC_KINO, b"clients": b"1"}
    data = discovery.INFO_RESPONSE + b"\\".join(v for pair in fields.items() for v in pair)
    rows = []
    for name, listing in kino.listing_variants(data, discovery.T5_PROTOCOL).items():
        window = lobby.Window(0, data, listing, preview=True)
        query = discovery.FRAMED_GETINFO_PREFIX + b"??"
        if (window.receive(1, "client", query) != ("server", discovery.T5_QUERY)
                or window.receive(1.1, "server", data) != ("client", listing)
                or window.receive(2, "client", lobby.REQUEST) is not None):
            raise ValueError("inconsistent preview")
        window.tick(lobby.PREVIEW_SECONDS)
        rows.append({"variant": name, "bytes": len(listing), "listings": window.counts["listings"]})
    return {"input": "synthetic", "trials": rows, "compatibility_established": False}


def report_path(log):
    path = log.absolute()
    profile = path.parent.parent
    if (path != path.resolve() or profile.parent != ROOT / ".lan-bridge-local"
            or not re.fullmatch("t5zr_loop_[a-f0-9]{32}", profile.name)
            or path != profile / "main" / "console.log" or not path.is_file()):
        raise ValueError("expected the launcher log")
    return profile / "bilan-kino.json"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--server-log", type=Path)
    parser.add_argument("--ps5", metavar="IP/PREFIX")
    parser.add_argument("--console-lan", action="store_true",
                        help="Guide the console discovery test on a private /24 to /30 LAN")
    args = parser.parse_args(argv)
    if args.console_lan and (not args.live or not args.ps5):
        parser.error("--console-lan requires --live and --ps5")
    if args.demo:
        if args.server_log is not None or args.ps5 is not None:
            parser.error("--demo must be used alone")
        print(json.dumps(demo(), indent=2))
        return 0
    if not args.server_log:
        parser.error("use the dedicated test launcher")
    report = {"input": "live", "trials": [], "compatibility_established": False}
    try:
        device = compat.lan_interface(args.ps5) if args.ps5 is not None else None
        if device and device.ip.is_loopback:
            raise ValueError("expected a LAN device")
        if args.console_lan and not 24 <= device.network.prefixlen <= 30:
            parser.error("--console-lan requires a /24 to /30 LAN")
        path = report_path(args.server_log)
        with open(path, "x", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as output:
            try:
                report["outcome"] = live(report, args.server_log, device, console_lan=args.console_lan)
            except (EOFError, KeyboardInterrupt):
                report.setdefault("outcome", "stopped")
            except (ValueError, OSError):
                report["outcome"] = "check_host_or_network"
            json.dump(report, output, indent=2)
    except (ValueError, OSError):
        parser.error("vérifie l'adresse, le profil de test et la disponibilité du fichier de bilan")
    print(json.dumps(report, indent=2))
    conclusion = {
        "all_empty": "Aucun des cinq formats n’a rendu le salon visible.",
        "console_empty": "Le salon n’est pas apparu sur la PS5 pendant cet essai.",
        "endpoint_measured": "Contrôle d’adresse terminé. Aucune connexion au jeu n’a été relayée.",
        "screen_errors": "Aucun salon confirmé. Au moins un essai a affiché une erreur.",
        "visible_without_reply": "Le salon apparaît déjà sans réponse du PC. Vérifier la liste en cache.",
        "visible_only": "Salon signalé visible. L’entrée reste à tester.",
        "inconclusive": "Mesure incomplète. Vérifier la recherche et le port source avant de conclure.",
        "host_changed": "La fiche du serveur a changé. Comparaison interrompue.",
        "no_direct_transport": "Aucun échange direct T5 confirmé après la sélection.",
        "two_seats_observed": "Deux places occupées sur le serveur. Vérifier l’identité du joueur à l’écran.",
        "unexpected_protocol": "Le journal ne confirme pas le protocole T5 attendu.",
        "check_host_or_network": "Vérifier le serveur de test, son journal et les paramètres LAN.",
    }.get(report["outcome"])
    if conclusion:
        say(conclusion)
    say("Bilan local enregistré dans le profil temporaire, fichier bilan-kino.json.")
    return int(report["outcome"] in ("unexpected_protocol", "check_host_or_network", "host_changed"))


if __name__ == "__main__":
    raise SystemExit(main())
