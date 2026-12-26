"""Send one connected Kino listing unchanged to a designated PC browser on the LAN."""

import argparse
import json
import socket
import subprocess
import time

from . import connected_listing as listing, discovery, party_codec, party_events
from .lan_menu import host_transport, select_host

SEARCH_SECONDS = 90
OBSERVE_SECONDS = 60
MAX_REQUESTS = 128
SWITCH = ("onlinegame 0;systemlink 1;com_useRawUDP 1;onlinegame;systemlink;com_useRawUDP;wait 45;"
          "onlinegame 1;systemlink 0;com_useRawUDP 0;com_useRawUDP;onlinegame;systemlink;party_playerCount;party_host")
RESULTS = {
    "no_join_marker": "Le journal du fixe ne montre aucune demande de place après la réponse.",
    "request_observed": "Le fixe a reçu une demande. Aucune admission confirmée.",
    "host_rejected": "Le journal du fixe signale un refus.",
    "count_only": "Le compteur a augmenté. Le journal ne permet pas de confirmer qui a rejoint.",
    "admission_unconfirmed": "Le journal mentionne une admission, mais la séquence est incomplète.",
    "ambiguous": "Événements contradictoires ou invitation simultanée. Refaire un seul essai.",
    "host_admission_observed": "Le fixe a enregistré la demande, l’admission et une place supplémentaire.",
}


def _owner(pid):
    if host_transport.local_owner(game_port=listing.PORT) != pid:
        raise ValueError("host changed")


def _before_send(path, sent, pid, players, deadline):
    _owner(pid)
    boundary = party_events.begin(path)
    if (not boundary or boundary.partial_line
            or not listing.restored_party(path, sent, until=boundary, players=players)):
        raise ValueError("unverified online host")
    report = party_events.finish(path, sent, end=boundary)
    if report["coverage"] != "complete_lines" or party_events.begin(path) != boundary:
        raise ValueError("unreliable publication boundary")
    markers = report["markers"]
    if any(key in markers for key in ("invite_sent", "host_join_request", "join_received", "member_rejected")):
        raise ValueError("another invitation or join")
    if time.monotonic() >= deadline:
        raise ValueError("stale listing")
    return boundary


def observation(data, players):
    """Report only a single ordered host sequence following the browser refresh."""
    states = list(listing._online_replies(data, published=True, players=players))
    count = next((int(v) for _, k, v in reversed(states) if k == b"party_playerCount"), None)
    accepted_at = -1
    markers = []
    watched = ("invite_sent", "join_received", "host_join_request", "member_accepted",
               "member_rejected", "mod_mismatch", "wrong_netcode", "session_id_unregistered",
               "session_id_rejected", "session_reset_received", "party_full", "no_public_slot")
    for index, raw in enumerate(party_events._complete_lines(data)):
        line = raw.strip()
        for key in watched:
            if party_events.PATTERNS[key].match(line):
                if key == "host_join_request" and not line.lower().startswith(b"request for 1 players "):
                    key = "multiple_players"
                if key == "member_accepted":
                    accepted_at = index
                markers.append(key)
    readback = [k for _, k, _ in states[-2:]] == [b"party_playerCount", b"party_host"]
    sequence = [m for m in markers if m in ("host_join_request", "member_accepted")]
    conflict = set(markers) - {"join_received", "host_join_request", "member_accepted"}
    if ("invite_sent" in markers or "multiple_players" in markers or len(sequence) != len(set(sequence))
            or ("member_accepted" in markers and conflict)):
        stage = "ambiguous"
    elif "member_rejected" in markers:
        stage = "ambiguous" if count == players + 1 else "host_rejected"
    elif "member_accepted" in markers:
        stage = ("host_admission_observed" if sequence == ["host_join_request", "member_accepted"]
                 and readback and states[-2][0] > accepted_at and count == players + 1 else "admission_unconfirmed")
    elif count == players + 1:
        stage = "count_only"
    elif "host_join_request" in markers or "join_received" in markers:
        stage = "request_observed"
    else:
        stage = "no_join_marker"
    return {"stage": stage, "post_listing_count": count, "host_readback": readback,
            "markers": list(dict.fromkeys(markers))}


def observe(path, published, pid, players):
    print(f"Réponse envoyée. Sur le portable, ouvre Kino-Compteur.cmd. Attendu = 1 serveur, {players} joueur(s).")
    print("Si le salon correspond, appuie sur C puis Y. Sinon annule. Ne lance pas la manche.")
    print(f"Après la tentative, saisis party_playerCount;party_host sur le fixe sous {OBSERVE_SECONDS} s.",
          flush=True)
    deadline = time.monotonic() + OBSERVE_SECONDS
    while True:
        _owner(pid)
        coverage, data = party_events._read_window(path, published)
        if coverage not in ("complete_lines", "no_writes", "no_complete_lines"):
            raise ValueError("unreliable log")
        report = observation(data or b"", players)
        if data and not data.endswith(b"\n"):
            if time.monotonic() >= deadline:
                raise ValueError("incomplete readback")
        elif report["host_readback"] or time.monotonic() >= deadline:
            return dict(report, coverage=coverage)
        time.sleep(0.25)


def publish(sender, peer, packet, state, sent, received, players, *, seed):
    """Keep the same source port during initial discovery and the first exact refresh."""
    path = listing.log_path()
    pid = state[3]
    deadline = received + SEARCH_SECONDS
    result = {"initial_sent": False, "refresh_sent": False, "stage": "no_fresh_search"}

    def send(limit):
        boundary = _before_send(path, sent, pid, players, limit)
        if sender.sendto(packet, peer) != len(packet):
            raise OSError("incomplete listing")
        return boundary

    if seed:
        send(deadline)
        result["initial_sent"] = True
    print("PRÊT · navigateur du portable · appuie une fois sur R et attends la réponse du fixe.", flush=True)
    for _ in range(MAX_REQUESTS):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return result
        sender.settimeout(remaining)
        try:
            query, source = sender.recvfrom(65535)
        except socket.timeout:
            return result
        now = time.monotonic()
        if now >= deadline:
            return result
        if source != peer or query != discovery.T5_QUERY:
            continue
        published = send(min(deadline, now + discovery.WINDOW_SECONDS))
        result.update(refresh_sent=True, browser_query=party_codec.describe_public(query))
        sender.close()
        result.update(observe(path, published, pid, players))
        return result
    return dict(result, stage="traffic_limit")


def trial(packet, state, sent, received, guest, players, *, seed):
    host, prefix = state[:2]
    if prefix != 24 or type(seed) is not bool:
        raise ValueError("private /24 required")
    host, guest = select_host.lan_pair(host, guest)
    party_codec.validate_pc_listing(packet, host, players)
    peer = (guest, discovery.PARTY_PORT)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(peer)
        if route.getsockname()[0] != host:
            raise ValueError("wrong LAN route")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sender.bind((host, select_host.PREVIEW_PORT))
        return publish(sender, peer, packet, state, sent, received, players, seed=seed)


def guided_setup():
    print("PC fixe · salon privé Kino dans Plutonium connecté, sans mod de menu, avant la manche.")
    print("Vérifie onlinegame 1, systemlink 0, com_useRawUDP 0, party_host 1 et showpackets 0.")
    print("Relève la valeur de logfile puis saisis logfile 2 et shortversion dans la console du fixe.")
    print("PC invité · lance Kino-Portable.cmd puis F9 et F5 au menu principal. Attends avant R.")
    print("Utilise un réseau privé de confiance. La fiche du jeu inclut le nom, les adresses et l'invitation.")
    print("BO1 peut la diffuser sur le LAN. La bascule temporaire peut interrompre le groupe.")
    players = input("Joueurs déjà présents sur le fixe (1 ou 2, Entrée pour annuler) > ").strip()
    if players not in ("1", "2"):
        return None
    address = input("IPv4 locale du PC invité hors du groupe > ").strip()
    if not address:
        return None
    guest = str(listing.private_ip(address))
    if input("Salon et destinataire vérifiés, lancer le test (o/N) ? ").strip().lower() != "o":
        return None
    return guest, int(players)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Tester la fiche PC native du salon Kino connecté.",
                                     allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--guided", action="store_true", help="Préparer le test pas à pas sur le fixe.")
    mode.add_argument("--confirm-connected-kino", action="store_true",
                        help="Confirmer un salon privé Kino avant la manche et un LAN de confiance.")
    parser.add_argument("--guest", metavar="IP", help="IPv4 privée du PC invité hors du groupe.")
    parser.add_argument("--players", type=int, choices=(1, 2),
                        help="Nombre de joueurs déjà présents, sans le PC invité.")
    parser.add_argument("--reply-only", action="store_true", help="Navigateur déjà initialisé, sans envoi initial.")
    args = parser.parse_args(argv)
    if args.guided and (args.guest is not None or args.players is not None or args.reply_only):
        parser.error("--guided doit être utilisé seul.")
    if not args.guided and (not args.guest or args.players is None):
        parser.error("--guest et --players sont requis.")
    try:
        if args.guided:
            setup = guided_setup()
            if setup is None:
                print("Essai annulé avant toute recherche.")
                return 1
            guest, players = setup
        else:
            guest, players = str(listing.private_ip(args.guest)), args.players
            print("BO1 peut diffuser la fiche avec le nom, les adresses et les données de session sur le LAN.")
        print(f"Kino connecté à {players}/4. Attends PRÊT avant de saisir cette ligne sur le fixe.")
        print(SWITCH, flush=True)

        def checked(packet, state, sent, received):
            return trial(packet, state, sent, received, guest, players, seed=not args.reply_only)

        result = listing.probe(on_lan_window=True, verified_party=checked, players=players, pc_guest=guest)
    except (EOFError, KeyboardInterrupt):
        print("Essai interrompu.")
        return 1
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        parser.error("Essai interrompu. Vérifie le salon, le réseau /24, les ports et les réglages du fixe.")
    finally:
        print("Vérifie onlinegame 1, systemlink 0 et com_useRawUDP 0. Rétablis la valeur initiale de logfile.")
    print(json.dumps(result, sort_keys=True))
    report = result.get("trial")
    if not report:
        print("Aucune fiche envoyée au portable. Vérifie le salon et le retour en ligne sur le fixe.")
        return 1
    if not report["refresh_sent"]:
        print("Aucune actualisation vérifiée du portable. Ne confirme pas de salon.")
        return 1
    print(RESULTS[report["stage"]])
    if not report["host_readback"]:
        print("Lecture finale du nombre de joueurs et du rôle d’hôte manquante.")
    print(f"Compare les écrans. L'entrée exige le même groupe à {players + 1}/4 sur chaque PC.")
    print("Sur le portable, saisis party_playerCount dans la console si le nombre est masqué.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
