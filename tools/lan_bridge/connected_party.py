"""One fresh Kino 2/4 announcement from a restored connected PC lobby."""

import argparse
from contextlib import nullcontext
import json
import socket
import subprocess
import time

from . import connected_listing, discovery, framed, observe_invitation, party_codec, party_events
from .lan_menu import host_transport, select_host


SEARCH_SECONDS = 90
JOIN_SECONDS = 45


def compare_windows():
    """Compare native listing references across one online interval. No console traffic."""
    first = previous = None

    def observe(packet, state, sent, received):
        nonlocal first, previous
        # Validate the original PC profile and field shapes. The preview omits
        # both invitation fields. Neither a reference nor a digest is reported.
        party_codec.to_console_listing(packet, state[0], party_codec.SESSION_PORT,
                                       connected=True, public_only=True)
        if not connected_listing.restored_party(connected_listing.log_path(), sent):
            raise ValueError("unverified online return")
        parts = discovery.party_body(packet).split(b"\\")
        current = next(value for key, value in zip(parts[::2], parts[1::2])
                       if key.lower() == b"secid")
        if current == b"0" * 16:
            return "zero_reference"
        if first is None:
            first = current
            previous = state, sent
            return "baseline"
        return "unchanged" if current == first else "changed"

    for window in (1, 2):
        print(f"Contrôle local {window}/2 · attendre PRÊT avant la bascule.", flush=True)
        result = connected_listing.probe(on_lan_window=True, verified_party=observe, previous=previous)
        label = result.get("trial", "inconclusive")
        if label != "baseline":
            break
    return {"windows_attempted": window, "listing_reference": label, "console_sent": 0}


def translate(packet, host, port):
    reply = party_codec.to_console_listing(packet, host, port, connected=True)
    info = discovery.describe(reply[:-2], framed=True)
    if (not discovery.valid_lan_checksum(reply) or info["missing_ps5_fields"]
            or info["protocol"] != discovery.PS5_PROTOCOL
            or (info["clients"], info["capacity"]) != (2, 4)):
        raise ValueError("unexpected translated listing")
    return reply


def one_search(listener, peer, reply, deadline, check):
    for _ in range(128):
        left = deadline - time.monotonic()
        if left <= 0:
            break
        listener.settimeout(left)
        try:
            data, source = listener.recvfrom(65535)
        except socket.timeout:
            break
        if source != peer or party_codec.to_pc_query(data) != discovery.PARTY_QUERY:
            continue
        cutoff = min(deadline, time.monotonic() + discovery.WINDOW_SECONDS)
        check()
        if time.monotonic() >= cutoff:
            break
        if listener.sendto(reply, peer) != len(reply):
            raise OSError("incomplete listing")
        return {"query": party_codec.describe_public(data), "reply": party_codec.describe_public(reply)}
    return None


def trial(packet, state, sent, received, guest, *, observer_socket=None, observer_end=None, direct=False):
    """Keep the original invitation in memory only. Never log the native listing."""
    host, prefix, _, pid, _ = state
    if direct and (not guest or observer_socket is not None):
        raise ValueError("direct discovery requires a console and no relay observer")
    path = connected_listing.log_path()
    deadline = received + SEARCH_SECONDS
    if observer_socket is not None:
        # Reserve time for address verification and the 15-second session window.
        deadline = min(deadline, observer_end - 30)

    published = None

    def check():
        if (host_transport.local_owner(game_port=connected_listing.PORT) != pid
                or not connected_listing.restored_party(path, sent, until=published)):
            raise ValueError("host changed")
        if published is not None:
            return connected_listing.after_listing(path, published)

    check()
    if guest is None:
        reply = translate(packet, host, party_codec.SESSION_PORT)
        return {"stage": "local_translation_only", "bytes": len(reply), "sent": 0}
    if prefix != 24:
        raise ValueError("expected private /24")
    host, guest = select_host.lan_pair(host, guest)
    peer = (guest, framed.PORT)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(peer)
        if route.getsockname()[0] != host:
            raise ValueError("wrong LAN route")
    # In direct mode BO1 owns the only session socket. Never bind its port or
    # substitute a relay after the console has selected the listing.
    with (nullcontext() if direct else socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as endpoint, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        port = party_codec.SESSION_PORT
        if endpoint is not None:
            endpoint.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            endpoint.bind((host, 0))
            port = endpoint.getsockname()[1]
            if port in (3074, 3075, 28960, 28964, 28965, framed.PORT):
                raise ValueError("unexpected temporary port")
        reply = translate(packet, host, port)
        if time.monotonic() >= deadline:
            raise ValueError("stale listing")
        # Only searches arriving after the group has returned online qualify.
        listener.bind(("0.0.0.0", framed.PORT))
        print("PRÊT · T5ZR-Amis · Kino 2/4 · une recherche de la console choisie", flush=True)
        decoded = one_search(listener, peer, reply, deadline, check)
        if not decoded:
            return {"stage": "no_fresh_search", "sent": 0}
        if direct:
            return {"stage": "direct_listing_sent", "sent": 1, "session_observed": False,
                    "ps5_discovery": decoded}
        published = party_events.begin(path)
        if not published or published.partial_line:
            raise ValueError("uncertain publication boundary")
        check()
        listener.close()
        print("Fiche envoyée une fois. Sélectionner T5ZR-Amis sans actualiser.", flush=True)
        end = time.monotonic() + JOIN_SECONDS
        options = {}
        if observer_socket is not None:
            end = min(end, observer_end)
            options["observer_socket"] = observer_socket
        session = select_host.relay_console_session(endpoint, guest, end, path, check,
                                                    loopback=True, allow_retries=True, **options)
        return {"stage": "listing_sent", "sent": 1, "post_listing_count": check(),
                "ps5_discovery": decoded, **session}


def run_trial(packet, state, sent, received, guest, witness):
    if not witness:
        return trial(packet, state, sent, received, guest)
    if not guest or state[1] != 24:
        raise ValueError("private console required")
    select_host.lan_pair(state[0], guest)

    def measured(sock, end):
        return trial(packet, state, sent, received, guest, observer_socket=sock, observer_end=end)

    return observe_invitation.observe(None, local_probe=measured, console_relay=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--confirm-connected-kino", action="store_true", required=True,
                        help="Confirmer Kino privé à 2/4. BO1 peut diffuser sa fiche sur le LAN.")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check-only", action="store_true", help="Traduction en mémoire, sans console.")
    modes.add_argument("--compare-windows", action="store_true",
                       help="Deux bascules manuelles et deux recherches sur le fixe, sans relais ni console.")
    modes.add_argument("--console", metavar="IP", help="Une réponse à cette console sur le même LAN privé.")
    modes.add_argument("--direct-console", metavar="IP",
                       help="Annonce unique du port réel du jeu. Sans relais ni observation de la session.")
    parser.add_argument("--witness", action="store_true", help="Compteur Windows facultatif pour --console.")
    args = parser.parse_args(argv)
    if args.witness and not args.console:
        parser.error("--witness requiert --console")
    try:
        target = args.console if args.console is not None else args.direct_console
        guest = str(connected_listing.private_ip(target)) if target is not None else None
        if args.compare_windows:
            result = compare_windows()
        elif args.direct_console is not None:
            result = connected_listing.probe(
                on_lan_window=True, verified_party=lambda *values: trial(*values, guest, direct=True))
        else:
            result = connected_listing.probe(
                on_lan_window=True, verified_party=lambda *values: run_trial(*values, guest, args.witness))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        parser.error("Mesure interrompue. Vérifier la fiche, le salon, le journal et les ports du jeu.")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
