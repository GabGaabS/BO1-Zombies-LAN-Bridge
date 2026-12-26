"""Pin one live Kino host in a private, short-lived Windows selector."""

import argparse
import base64
from collections import Counter
import ipaddress
import os
from pathlib import Path
import re
import socket
import time

if __package__:
    from . import host_transport, run, status
    from .. import discovery, framed, lobby, party_codec, party_events, party_link, private_lobby
else:
    import run, status
    import host_transport
    import discovery, framed, lobby, party_codec, party_events, party_link, private_lobby


PORT = discovery.PARTY_PORT
# Single, reusable source for the discovery check. r5369 can retain the first
# address for each IPv4 across refreshes even after that source socket closes.
PREVIEW_PORT = 28965
SESSION_PORT = party_codec.SESSION_PORT
TTL = 1800
TRIAL_SECONDS = 15


def lan_pair(address, guest):
    host = ipaddress.IPv4Address(address)
    peer = ipaddress.IPv4Address(guest)
    subnet = ipaddress.IPv4Network((host, 24), strict=False)
    if not any(subnet.subnet_of(ipaddress.ip_network(net))
               for net in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")):
        raise ValueError("Adresse privée attendue.")
    if host == peer or any(ip not in subnet or ip in (subnet.network_address, subnet.broadcast_address)
                           for ip in (host, peer)):
        raise ValueError("Deux PC distincts du même LAN /24 sont requis.")
    return str(host), str(peer)


def read_host(data, address):
    if status.status(data) != status.HOST:
        raise ValueError("Le dernier relevé F6 ne confirme pas le salon LAN.")
    text = re.sub(rb"\^[0-9]", b"", data)
    snap = text.rsplit(status.HEADER, 1)[-1]
    fields = dict(status.REPLY.findall(snap))
    name = fields.get(b"sv_hostname", b"")
    if fields.get(b"shortversion") not in (b"r5369", b"r5417"):
        raise ValueError("Ce sélecteur nécessite la version T5 r5369 ou r5417.")
    if (fields.get(b"mapname") != b"frontend"
            or fields.get(b"fs_game") != b"mods/t5zr_party"
            or not re.fullmatch(rb"Kino-[0-9a-f]{8}", name)
            or b"Loading fastfile 'zombie_theater'" in snap):
        raise ValueError("Le profil ou le nom du salon a changé.")
    segment = re.split(rb"(?m)^(?:logfile opened|----- FS_Startup -----)", text)[-1]
    bindings = re.findall(rb"(?m)^(?:Binding to |Bound DW port to )[^\r\n]*", segment)
    if bindings[-6:] != [b"Binding to " + address.encode() + b":3074", b"Bound DW port to 3074"] * 3:
        raise ValueError("Les trois ouvertures de session ne confirment pas le LAN.")
    return name.decode("ascii")


def settings_prefix(name):
    if not re.fullmatch(r"Kino-[0-9a-f]{8}", name):
        raise ValueError("Nom de test invalide.")
    return lobby.RESPONSE + b' "mods/t5zr_party" "' + name.encode("ascii") + b'" "frontend" "zom"'


def verify(address, name):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        sock.connect((address, PORT))
        sock.send(lobby.REQUEST)
        reply = sock.recv(1025)
    verify_settings(reply, name)


def verify_settings(reply, name):
    prefix = settings_prefix(name)
    if len(reply) > 1024 or not reply.startswith(prefix) or reply[len(prefix):len(prefix)+1] not in (
            b" ", b"\n", b"\x00", b""):
        raise ValueError("La réponse du jeu ne correspond pas au salon choisi.")


def checked_host(profile, address, guest):
    address, guest = lan_pair(address, guest)
    if not re.fullmatch(r"kino_lan_party_[a-z0-9_]{8}", profile):
        raise ValueError("Profil de test invalide.")
    log = run.PROFILES / profile / run.PARTY / "console.log"
    if log.resolve() != log or log.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Journal non pris en charge.")
    name = read_host(log.read_bytes(), address)
    verify(address, name)
    if read_host(log.read_bytes(), address) != name:
        raise ValueError("Le salon vient de changer.")
    return name


def broadcast_source():
    """Ask the routing table only. UDP connect here sends no application data."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        route.connect(("255.255.255.255", PORT))
        return route.getsockname()[0]


def native_replies(address, outgoing, *, query=discovery.PARTY_QUERY):
    """A wildcard socket can receive the game's reply on its other local interface."""
    if query != discovery.PARTY_QUERY:
        raise ValueError("Recherche du groupe non reconnue.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("0.0.0.0", 0))
        listener.sendto(query, (address, PORT))
        deadline = time.monotonic() + 2
        while (left := deadline - time.monotonic()) > 0:
            listener.settimeout(left)
            try:
                data, (host, port) = listener.recvfrom(1025)
            except socket.timeout:
                break
            if (port == PORT and host in (address, outgoing) and len(data) <= 1024
                    and data.startswith(discovery.INFO_RESPONSE)):
                yield host, data


def local_probe(profile, address, guest):
    """Let T5 publish its own reply once. Never save or forward its contents."""
    address, guest = lan_pair(address, guest)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((address, 0))
    checked_host(profile, address, guest)
    outgoing = broadcast_source()
    print("Route de diffusion Windows", "LAN du portable" if outgoing == address else "autre interface")
    sources = {outgoing: "autre interface de diffusion", address: "LAN du portable"}
    seen = {sources[host] for host, _ in native_replies(address, outgoing)}
    if seen:
        return "infoResponse reçue sur " + " et ".join(sorted(seen))
    return "Aucune infoResponse locale en deux secondes."


def native_count(packet):
    """Read the occupancy in a fresh pregame listing, without returning session fields."""
    try:
        values = discovery.fields(discovery.INFO_RESPONSE + discovery.party_body(packet), framed=False)
    except ValueError:
        raise ValueError("Champs de la fiche native non reconnus.") from None
    if (values.get(b"challenge") != discovery.SEARCH_LABEL
            or values.get(b"protocol") != str(discovery.T5_PROTOCOL).encode()
            or values.get(b"mapname") != b"zombie_theater" or values.get(b"gametype") != b"zom"
            or values.get(b"game", b"mods/t5zr_party") != b"mods/t5zr_party"):
        raise ValueError("La fiche native ne correspond pas au profil Kino.")
    if values.get(b"clients") not in (b"1", b"2", b"3", b"4") or values.get(b"com_maxclients") != b"4":
        raise ValueError("Nombre de joueurs incompatible avec un hôte Kino à quatre places.")
    if not all(values.get(k) for k in discovery.SESSION):
        raise ValueError("Fiche de groupe incomplète.")
    return int(values[b"clients"])


def check_native(packet):
    if native_count(packet) != 1:
        raise ValueError("La fiche native ne confirme pas 1/4.")


def _checked_route(packet, address, *, require_vacant):
    check_native(packet)
    body = discovery.party_body(packet)
    parts = body.split(b"\\")
    # Keep separators, field case, other values and the original suffix intact.
    start = len(discovery.INFO_RESPONSE) + int(packet[len(discovery.INFO_RESPONSE):].startswith(b"\\"))
    for name, value in zip(parts[::2], parts[1::2]):
        start += len(name) + 1
        if name.lower() == b"hostaddr":
            return start, party_codec.pc_route(value, address, require_vacant=require_vacant)
        start += len(value) + 1
    raise ValueError("Adresse du salon manquante.")


def lan_destination(packet, address, *, fill_unused=False, local_slots_only=False, relay=False):
    """Use the host's own LAN endpoint only for a verified loopback or vacant slot."""
    start, route = _checked_route(packet, address, require_vacant=fill_unused or local_slots_only)
    if sum((fill_unused, local_slots_only, relay)) > 1:
        raise ValueError("Un seul changement de route à la fois.")
    endpoint = route[:4] + (PREVIEW_PORT if relay else SESSION_PORT).to_bytes(2, "little")
    local = endpoint + route[6:18]
    if fill_unused or local_slots_only:
        local = route[:6] * 3
    tail = route[18:] if local_slots_only else endpoint + route[24:]
    changed = base64.b64encode(local + tail)
    return packet[:start] + changed + packet[start + len(changed):]


def fresh_listing(profile, address, guest, selected, *, query=discovery.PARTY_QUERY):
    if checked_host(profile, address, guest) != selected:
        raise ValueError("Le profil de test a changé.")
    # Keep the settings request and party discovery in separate game frames.
    time.sleep(0.06)
    for _, packet in native_replies(address, broadcast_source(), query=query):
        return packet
    raise ValueError("Aucune réponse native du jeu.")


def console_listing(packet, address, *, public_only=False, port=SESSION_PORT):
    """Verify the game-issued route before translating the discovery message."""
    return party_codec.to_console_listing(packet, address, port, public_only=public_only)


def console_probe(profile, address, guest, selected, *, local_only, public_only=False, endpoint=None,
                  deadline=None):
    """Serve one listing. Only the explicit trial supplies a session socket."""
    address, guest = lan_pair(address, guest)
    port = SESSION_PORT
    if endpoint is not None:
        bound, port = endpoint.getsockname()
        if (local_only or public_only or bound != address or not 1024 <= port <= 65535
                or port in (SESSION_PORT, 3075, 28960, PORT, framed.PORT, PREVIEW_PORT)):
            raise ValueError("Le relais doit être lié à un port temporaire du fixe.")
    peer = (guest, framed.PORT)

    def build_reply(query=discovery.PARTY_QUERY):
        packet = fresh_listing(profile, address, guest, selected, query=query)
        reply = console_listing(packet, address, public_only=public_only, port=port)
        info = discovery.describe(reply[:-2], framed=True)
        missing = sorted(k.decode() for k in discovery.SESSION) if public_only else []
        if (not discovery.valid_lan_checksum(reply) or info["missing_ps5_fields"] != missing
                or (public_only and info["session"]["state"] != "absent")):
            raise ValueError("Fiche de découverte non conforme.")
        return reply

    if local_only:
        reply = build_reply()
        print(f"Contrôle local uniquement · {len(reply)} octets · 1/4 · aucun transfert")
        return

    if checked_host(profile, address, guest) != selected:
        raise ValueError("Le profil de test a changé.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(peer)
        if route.getsockname()[0] != address:
            raise ValueError("La route Windows ne correspond pas au LAN choisi.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # A broadcast arrives on the wildcard socket. Replies are unicast only.
        listener.bind(("0.0.0.0", framed.PORT))
        end = time.monotonic() + 120
        if deadline is not None:
            end = min(end, deadline)
        searches = Counter()
        print("En attente d’une recherche LAN de la machine choisie.", flush=True)
        for _ in range(128):
            left = end - time.monotonic()
            if left <= 0:
                break
            listener.settimeout(left)
            try:
                data, source = listener.recvfrom(65535)
            except socket.timeout:
                break
            if source[0] != guest:
                continue
            if source != peer:
                searches["other_source_port"] += 1
                continue
            query = party_codec.to_pc_query(data)
            if query is None:
                searches["invalid_checksum" if data.startswith(discovery.FRAMED_GETINFO_PREFIX)
                         and not discovery.valid_lan_checksum(data) else "unknown_format"] += 1
                continue
            searches["valid_search"] += 1
            cutoff = min(end, time.monotonic() + discovery.WINDOW_SECONDS)
            if time.monotonic() >= cutoff:
                searches["expired"] += 1
                break
            reply = build_reply(query)
            if time.monotonic() >= cutoff:
                searches["listing_late"] += 1
                break
            if endpoint is not None and end - time.monotonic() < TRIAL_SECONDS:
                print("Trop tard pour réserver la fenêtre de connexion. Aucune annonce envoyée.")
                return
            if listener.sendto(reply, peer) != len(reply):
                raise OSError("Envoi incomplet.")
            print(f"Fiche LAN envoyée en unicast · {len(reply)} octets · 1/4 · entrée non vérifiée", flush=True)
            if endpoint is not None:
                return end
            return
        print("Aucune réponse envoyée.", dict(searches) if searches else "Aucun message du pair choisi.")


def wait_for_observer(port, control_port=None, *, invitation=None, connected_control=False, console_relay=False):
    """Reserve the sender first. Only the optional Windows observer signals readiness."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    name = f"Local\\BO1-Receive-{os.getpid()}-{port}"
    command = f"BO1-Receive.exe --watch {port}"
    if sum((control_port is not None, invitation is not None, connected_control, console_relay)) > 1:
        raise ValueError("Un seul mode de mesure à la fois.")
    if connected_control:
        name = f"Local\\BO1-Local-{os.getpid()}-{port}"
        command = f"BO1-Invite.exe --local {port}"
    if console_relay:
        name = f"Local\\BO1-Console-{os.getpid()}-{port}"
        command = f"BO1-Invite.exe --console-relay {port}"
    if control_port is not None:
        name = f"Local\\BO1-Pair-{os.getpid()}-{port}-{control_port}"
        command = f"BO1-Pair.exe --pair {port} {control_port}"
    if invitation is not None:
        local, peer = lan_pair(*invitation)
        name = f"Local\\BO1-Invite-{os.getpid()}-{port}"
        command = f"BO1-Invite.exe --invite {port} {local} {peer}"
    ctypes.set_last_error(0)
    ready = kernel.CreateEventW(None, True, False, name)
    if not ready:
        raise ValueError("Événement de synchronisation indisponible.")
    try:
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            raise ValueError("Événement de synchronisation déjà utilisé.")
        print(f"En attente du témoin Windows · {command}", flush=True)
        limit = time.monotonic() + 90
        while time.monotonic() < limit:
            status_code = kernel.WaitForSingleObject(ready, 250)
            if status_code == 0:
                seconds = 20 if connected_control else 80 if invitation or console_relay else 110
                return time.monotonic() + seconds  # leave headroom for ETW shutdown
            if status_code != 258:  # WAIT_TIMEOUT
                break
        raise ValueError("Témoin Windows non confirmé. Aucune annonce envoyée.")
    finally:
        kernel.CloseHandle(ready)


def pair_owner(profile, address, selected):
    if not re.fullmatch(r"kino_lan_party_[a-z0-9_]{8}", profile):
        raise ValueError("Profil de test invalide.")
    log = party_events.lan_profile_log(profile)
    if log.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Journal non pris en charge.")
    data = log.read_bytes()
    if read_host(data, address) != selected or host_transport.read_transport(data, selected) != b"1":
        raise ValueError("Le témoin nécessite le même salon LAN à 1/4 avec com_useRawUDP 1.")
    return host_transport.local_owner()


def paired_receive_control(profile, address, selected, *, console=None):
    """Keep the settings control separate from either a local probe or a live console trial."""
    if os.name != "nt":
        raise ValueError("Le témoin de réception nécessite Windows.")
    if console is not None:
        address, console = lan_pair(address, console)
    pid = pair_owner(profile, address, selected)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as trial, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
        for sock in (trial, control):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", 0))
            sock.settimeout(2)
        deadline = wait_for_observer(trial.getsockname()[1], control.getsockname()[1])

        def check():
            if pair_owner(profile, address, selected) != pid or time.monotonic() >= deadline:
                raise ValueError("Mesure invalide, délai dépassé ou jeu modifié.")

        check()
        peer = ("127.0.0.1", PORT)
        control.sendto(lobby.REQUEST, peer)
        reply, source = control.recvfrom(1025)
        if source != peer:
            raise ValueError("Source du témoin inattendue.")
        verify_settings(reply, selected)
        print("28964 · connectRes du salon confirmé.", flush=True)
        check()
        if console is not None:
            # Keep both senders reserved. Only intact game messages use the trial source.
            return console_trial(profile, address, console, selected, loopback=True, allow_retries=True,
                                 observer_socket=trial, deadline=deadline)
        peer = ("127.0.0.1", SESSION_PORT)
        trial.sendto(lobby.REQUEST, peer)
        try:
            reply, source = trial.recvfrom(1025)
        except socket.timeout:
            result = "aucun retour en deux secondes"
        except ConnectionResetError:
            result = "port signalé inaccessible"
        else:
            if source != peer:
                result = "retour d’une autre source, ignoré"
            else:
                try:
                    verify_settings(reply, selected)
                    result = "connectRes du salon confirmé"
                except ValueError:
                    result = "réponse différente"
        check()
        print(f"3074 · {result}. Comparer les compteurs avant de conclure.")


def console_receive_trial(profile, address, guest, selected, *, control_only=False, switch=False):
    if os.name != "nt":
        raise ValueError("Le témoin recvfrom nécessite Windows.")
    if checked_host(profile, address, guest) != selected:
        raise ValueError("Le salon LAN a changé.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sender.bind(("127.0.0.1", 0))
        deadline = wait_for_observer(sender.getsockname()[1])
        if switch:
            guard = host_transport.TransportCheck(party_events.lan_profile_log(profile), selected)
            return console_trial(profile, address, guest, selected, loopback=True, allow_retries=True,
                                 observer_socket=sender, deadline=deadline, transport=guard)
        if control_only:
            # Same game process and reserved sender as the trial, but a separate
            # game socket with a known reply. Do not mix it with session packets.
            if checked_host(profile, address, guest) != selected or time.monotonic() >= deadline:
                raise ValueError("Le contrôle local a expiré ou le salon a changé.")
            peer = ("127.0.0.1", PORT)
            sender.settimeout(2)
            sender.sendto(lobby.REQUEST, peer)
            reply, source = sender.recvfrom(1025)
            if source != peer:
                raise ValueError("Source du témoin inattendue.")
            verify_settings(reply, selected)
            print(f"Témoin BO1 local validé · {len(lobby.REQUEST)} octets envoyés · connectRes reçu · aucune annonce")
            return
        return console_trial(profile, address, guest, selected, loopback=True, allow_retries=True,
                             observer_socket=sender, deadline=deadline)


def console_trial(profile, address, guest, selected, *, loopback=False, allow_retries=False,
                  observer_socket=None, deadline=None, transport=None):
    """Check only the advertised LAN socket, then pass the game's own messages intact."""
    address, guest = lan_pair(address, guest)
    if allow_retries and not loopback:
        raise ValueError("Les réessais exigent le relais local.")
    if transport is not None and (not allow_retries or observer_socket is None or deadline is None):
        raise ValueError("La comparaison nécessite le témoin Windows et la boucle locale.")

    def check():
        if transport is not None:
            transport.check()
        elif checked_host(profile, address, guest) != selected:
            raise ValueError("Le salon LAN a changé.")

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # The PC browser needs a stable source port. A new console attempt uses
        # its own socket so that an earlier endpoint cannot authorize this one.
        sock.bind((address, 0))
        end = console_probe(profile, address, guest, selected, local_only=False, endpoint=sock,
                            deadline=deadline)
        if end is None:
            return
        if transport is not None:
            transport.wait(sock, end - TRIAL_SECONDS)
        relay_console_session(sock, guest, end, party_events.lan_profile_log(profile), check,
                              loopback=loopback, allow_retries=allow_retries, observer_socket=observer_socket)
        if transport is not None:
            print("Après annonce, contrôle des deux ports et du relevé local uniquement.")
        else:
            print("Les sondes connectReq du relais ne confirment pas la lecture des demandes de session.")


def relay_console_session(sock, guest, end, log, check, *, loopback=False, allow_retries=False,
                          observer_socket=None):
    """Use the socket just advertised. The caller must reject any host change in check()."""
    if allow_retries and not loopback:
        raise ValueError("Les réessais exigent le relais local.")
    endpoint = sock.getsockname()
    _, guest = lan_pair(endpoint[0], guest)
    link = party_link.PartyLink((guest, SESSION_PORT), endpoint)
    host_checks_ok = 0

    def checked():
        nonlocal host_checks_ok
        if check() is False:
            raise ValueError("Le salon a changé.")
        host_checks_ok += 1

    initial = party_events.begin(log)
    exchange = None
    for _ in range(128):
        left = end - time.monotonic()
        if left <= 0:
            break
        sock.settimeout(left)
        try:
            data, peer = sock.recvfrom(65535)
        except socket.timeout:
            break
        now = time.monotonic()
        if now >= end:
            break
        action, message = link.receive(data, peer, now)
        if action is None:
            continue
        if action == "address":
            checked()
            if time.monotonic() >= min(now + 2, end):
                print("Délai de vérification du fixe dépassé avant confirmation.")
                break
            if sock.sendto(message, peer) != len(message):
                raise OSError("Envoi incomplet.")
            link.sent_address(time.monotonic())
            continue
        if action != "session":
            raise ValueError("Étape de session inconnue.")
        if end - now < TRIAL_SECONDS:
            print("Fenêtre de connexion incomplète. Demande reçue trop tard, non transmise.")
            break
        print("Réponse d’adresse envoyée · demande de session reçue", flush=True)
        report = private_lobby.relay_session(sock, peer, message, end, local_interface=not loopback,
                                             headers=True, owner_check=checked, allow_retries=allow_retries,
                                             observer_socket=observer_socket)
        exchange = party_link.outcome(report)
        break
    address = link.summary()
    if exchange is None:
        print("Aucune demande relayée. Adresse", address)
    else:
        print("Adresse", address, "Échange", exchange)
    journal = party_events.finish_console_trial(log, initial, host_checks_ok)
    print("Journal du fixe après annonce", journal)
    return {"address": address, "exchange": exchange, "journal": journal}


def publish_native(profile, address, guest, selected, *, reply_only=False, local_destination=False,
                   fill_unused=False, local_slots_only=False):
    """Send fresh discovery replies to one designated game. No session traffic is proxied."""
    address, guest = lan_pair(address, guest)
    if local_slots_only and (not reply_only or local_destination or fill_unused):
        raise ValueError("Compléter uniquement les emplacements LAN exige une réponse unique sur demande.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sender.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sender.bind((address, PREVIEW_PORT))
        sender.connect((guest, PORT))

        def send_native(_):
            packet = fresh_listing(profile, address, guest, selected)
            if local_destination or fill_unused or local_slots_only:
                packet = lan_destination(packet, address, fill_unused=fill_unused, local_slots_only=local_slots_only)
            else:
                check_native(packet)
            if sender.send(packet) != len(packet):
                raise OSError("Envoi incomplet.")
            if local_slots_only:
                message = "envoyée avec les emplacements LAN complétés et la boucle locale intacte"
            elif fill_unused:
                message = "envoyée avec les emplacements LAN complétés"
            elif local_destination:
                message = "envoyée avec la destination LAN"
            else:
                message = "transmise intacte au portable"
            print(f"Fiche native Kino 1/4 {message}.", flush=True)

        if not reply_only:
            send_native(0)
        count = watch_info(sender, send_native, reply_only=True)
        print(f"Demandes du navigateur traitées = {count}", flush=True)


def trial_join(profile, address, guest, selected, *, seed=False):
    """Keep the proven discovery socket open for a single bounded LAN join."""
    address, guest = lan_pair(address, guest)
    browser = (guest, PORT)
    laptop, desktop = (guest, SESSION_PORT), (address, SESSION_PORT)
    sent = {laptop: 0, desktop: 0}
    extra = {"recherche": 0, "jeu": 0, "autre": 0, "taille": 0}
    refreshed_at = None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((address, PREVIEW_PORT))

        def advertise():
            reply = lan_destination(fresh_listing(profile, address, guest, selected), address, relay=True)
            if time.monotonic() >= end:
                raise TimeoutError("Délai de recherche expiré.")
            if sock.sendto(reply, browser) != len(reply):
                raise OSError("Envoi incomplet.")

        end = time.monotonic() + 120
        if seed:
            advertise()
            print("Fiche initiale envoyée. La confirmation sur demande reste obligatoire.", flush=True)
        print("En attente de la recherche LAN du portable.", flush=True)
        while (left := end - time.monotonic()) > 0:
            sock.settimeout(left)
            try:
                # Windows raises WSAEMSGSIZE for a truncated datagram.
                packet, source = sock.recvfrom(65535)
            except socket.timeout:
                break
            if time.monotonic() >= end:
                break
            if refreshed_at is None:
                if source != browser or packet != discovery.T5_QUERY:
                    continue
                advertise()
                refreshed_at = time.monotonic()
                print("Fiche native Kino 1/4 envoyée. En attente de la connexion.", flush=True)
                continue
            # Count unexpected laptop traffic separately. Never learn a new
            # relay destination from it or print port numbers or payloads.
            if source[0] == guest and source != laptop:
                if source == browser:
                    extra["recherche" if packet == discovery.T5_QUERY else "jeu"] += 1
                else:
                    extra["autre"] += 1
                continue
            if source not in sent or (source == desktop and not sent[laptop]):
                continue
            if not packet or len(packet) > 2048:
                if source == laptop:
                    extra["taille"] += 1
                continue
            if sent[source] >= 12:
                continue
            if not sent[laptop]:
                end = min(end, time.monotonic() + 15)
                print("Premier datagramme de session du portable reçu.", flush=True)
            target = desktop if source == laptop else laptop
            if sock.sendto(packet, target) != len(packet):
                raise OSError("Envoi incomplet.")
            sent[source] += 1
            if sent[desktop] == sent[laptop] == 12:
                break
        if refreshed_at is not None:
            observed = max(0, min(time.monotonic(), end) - refreshed_at)
            print(f"Durée observée après la réponse à R = {observed:.1f} s")
    print(f"Fiche = {int(refreshed_at is not None)}, portable vers fixe = {sent[laptop]}, fixe vers portable = {sent[desktop]}")
    print("Datagrammes du portable écartés après la réponse", " ".join(f"{k}={v}" for k, v in extra.items()))


def build(profile, address, guest):
    name = checked_host(profile, address, guest)
    template = (run.HERE / "select_host.cmd").read_text(encoding="ascii")
    body = template.replace("__HOST__", address).replace("__GUEST__", guest).replace("__LABEL__", name)
    body = body.replace("__UNTIL__", str(int(time.time()) + TTL))
    target = run.PROFILES / f"Choisir-{name}.cmd"
    with target.open("x", encoding="ascii", newline="\r\n") as out:
        out.write(body)
    return target


def public_listing(name, address=None, *, repeat_lan=False):
    """PC discovery. Only the game itself can open or accept a session."""
    if not re.fullmatch(r"Kino-[0-9a-f]{8}", name):
        raise ValueError("Nom de test invalide.")
    fields = (b"challenge", discovery.SEARCH_LABEL, b"protocol", str(discovery.T5_PROTOCOL).encode(),
              b"hostname", name.encode(), b"mapname", b"zombie_theater", b"gametype", b"zom",
              b"com_maxclients", b"4", b"game", b"mods/t5zr_party")
    if repeat_lan and address is None:
        raise ValueError("Adresse LAN manquante.")
    if address is not None:
        # T5 PC writes three local endpoints, one public endpoint and a flag.
        # On this LAN the two usable endpoints are the same. No session credentials.
        endpoint = ipaddress.IPv4Address(address).packed + (3074).to_bytes(2, "little")
        # A/B check: keep the exact same host even if a different slot is read.
        alternate = endpoint if repeat_lan else b"\x00\xff\x00\xff\x00\x00"
        route = endpoint + alternate * 2 + endpoint + b"\x01"
        fields += (b"clients", b"1", b"hostaddr", base64.b64encode(route))
    # Native T5 PC's info string starts with a separator, unlike the dedicated server.
    return discovery.INFO_RESPONSE + b"\\" + b"\\".join(fields)


def watch_info(sender, send, *, reply_only=False):
    """Keep the same endpoint. Always reserve a reply for a late native ping."""
    deadline = time.monotonic() + (120 if reply_only else 60)
    if not reply_only:
        send(0)
    requests = 0
    print("En attente du navigateur LAN.", flush=True)
    while (remaining := deadline - time.monotonic()) > 0:
        sender.settimeout(remaining)
        try:
            query = sender.recv(1025)
        except socket.timeout:
            break
        if query != discovery.T5_QUERY or time.monotonic() >= deadline:
            continue
        requests += 1
        send(0 if reply_only else requests)
        if reply_only or requests == 2:
            break
    return requests


def publish(profile, address, guest, selected, *, solo_host=False, watch=False, reply_only=False, repeat_lan=False):
    """One explicit, identified destination. No forwarding of traffic or invitations."""
    address, guest = lan_pair(address, guest)
    if reply_only and not watch:
        raise ValueError("Écoute requise pour une réponse unique.")
    packet = public_listing(selected, address if solo_host else None, repeat_lan=repeat_lan)
    if watch:
        # BO1 can print the optional second line when adding a new LAN entry.
        packet += b"\n" + selected.encode("ascii") + b"\n"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        if watch and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sender.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sender.bind((address, PREVIEW_PORT if watch else 0))
        sender.connect((guest, PORT))

        def send(index):
            if checked_host(profile, address, guest) != selected:
                raise ValueError("L'hôte a changé. Arrêt de l'annonce.")
            if sender.send(packet) != len(packet):
                raise OSError("Envoi incomplet.")
            kind = "Réponse à getinfo" if watch and (reply_only or index) else "Annonce de découverte"
            print(f"{kind} {index + 1}/{1 if reply_only else 3} envoyée.", flush=True)

        if watch:
            count = watch_info(sender, send, reply_only=reply_only)
            print(f"Demandes getinfo xxx traitées = {count}", flush=True)
        else:
            for index in range(3):
                if index:
                    time.sleep(10)
                send(index)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile")
    parser.add_argument("address")
    parser.add_argument("guest", nargs="?")
    preview = parser.add_mutually_exclusive_group()
    preview.add_argument("--native-local", action="store_true",
                         help="Une recherche vers le jeu de ce PC. BO1 peut diffuser sa vraie fiche sur le LAN.")
    preview.add_argument("--native-count", metavar="NOM",
                         help="Lire le nombre de joueurs de la fiche du fixe sans la transférer au portable")
    preview.add_argument("--console-check", metavar="NOM",
                         help="Vérifier en mémoire la découverte console du groupe LAN sans la transmettre")
    preview.add_argument("--console-preview", metavar="NOM",
                         help="Sur demande, répondre une fois sans adresse ni champs de session")
    preview.add_argument("--console-once", metavar="NOM",
                         help="Une fiche de groupe avec invitation native au seul appareil LAN désigné, sur demande")
    preview.add_argument("--console-relay", metavar="NOM",
                         help="Fiche du groupe et relais court de 15 secondes sur le fixe, 12 messages par sens")
    preview.add_argument("--console-loopback", metavar="NOM",
                         help="Même essai, le relais joint le port 3074 du jeu sur la boucle locale du fixe")
    preview.add_argument("--console-loopback-retries", metavar="NOM",
                         help="Boucle locale avec cinq retransmissions identiques du client au maximum")
    preview.add_argument("--console-receive", metavar="NOM",
                         help="Même essai après étalonnage de l’observateur Windows sur le fixe")
    preview.add_argument("--receive-control", metavar="NOM",
                         help="Contrôle local du compteur sur le port de jeu, sans annonce ni essai console")
    preview.add_argument("--receive-pair", metavar="NOM",
                         help="Comparer les lectures sur 28964 et 3074 en boucle locale, sans invité")
    preview.add_argument("--console-witness", metavar="NOM",
                         help="Témoin local sur 28964 puis essai console sur 3074 avec deux sources distinctes")
    preview.add_argument("--console-switch", metavar="NOM",
                         help="Comparer le transport de l’hôte après la découverte, avec le témoin Windows")
    preview.add_argument("--native-party", metavar="NOM",
                         help="Fiche native du salon 1/4 au portable, puis une réponse sur demande")
    preview.add_argument("--native-reply", metavar="NOM",
                         help="Une seule fiche native sur demande du portable, sans envoi initial")
    preview.add_argument("--native-lan-party", metavar="NOM",
                         help="Fiche native avec la destination LAN au démarrage puis sur une seule demande")
    preview.add_argument("--native-lan-reply", metavar="NOM",
                         help="Sur demande, remplacer seulement la quatrième IPv4 de boucle locale par celle du fixe")
    preview.add_argument("--native-fill-reply", metavar="NOM",
                         help="Sur demande, corriger la boucle locale et compléter les deux adresses LAN vides")
    preview.add_argument("--native-local-slots-reply", metavar="NOM",
                         help="Sur une seule demande, compléter les deux adresses LAN vides et conserver la boucle locale")
    preview.add_argument("--native-join", metavar="NOM",
                         help="Sur demande, utiliser le port de recherche pour un essai de connexion de 15 s")
    preview.add_argument("--native-join-start", metavar="NOM",
                         help="Même essai avec une première fiche pour le navigateur LAN vide du portable")
    preview.add_argument("--publish", metavar="NOM", help="Trois annonces au portable, affichage uniquement")
    preview.add_argument("--solo-host", metavar="NOM", help="Hôte seul confirmé, annoncer 1/4 et son adresse LAN")
    preview.add_argument("--watch-info", metavar="NOM", help="Hôte seul, 60 s et trois annonces, réponses comprises")
    preview.add_argument("--reply-once", metavar="NOM", help="Hôte seul, 120 s, une réponse sur demande uniquement")
    preview.add_argument("--same-lan", metavar="NOM", help="Comme --watch-info avec la même adresse dans les trois emplacements LAN")
    args = parser.parse_args(argv)
    if (args.guest is None) != (args.receive_pair is not None):
        parser.error("L'adresse de l'invité est requise sauf avec --receive-pair, qui l'exclut.")
    try:
        watch = args.watch_info or args.reply_once or args.same_lan
        initial = args.native_party or args.native_lan_party
        requested = args.native_reply or args.native_lan_reply or args.native_fill_reply or args.native_local_slots_reply
        if args.receive_pair is not None:
            paired_receive_control(args.profile, args.address, args.receive_pair)
        elif args.console_witness is not None:
            paired_receive_control(args.profile, args.address, args.console_witness, console=args.guest)
        elif args.native_local:
            print(local_probe(args.profile, args.address, args.guest))
        elif args.native_count:
            count = native_count(fresh_listing(args.profile, args.address, args.guest, args.native_count))
            print(f"Fiche LAN du fixe · {count}/4")
        elif args.receive_control:
            console_receive_trial(args.profile, args.address, args.guest, args.receive_control, control_only=True)
        elif args.console_switch:
            console_receive_trial(args.profile, args.address, args.guest, args.console_switch, switch=True)
        elif args.console_receive:
            console_receive_trial(args.profile, args.address, args.guest, args.console_receive)
        elif args.console_relay or args.console_loopback or args.console_loopback_retries:
            local = args.console_loopback or args.console_loopback_retries
            console_trial(args.profile, args.address, args.guest, args.console_relay or local,
                          loopback=bool(local), allow_retries=bool(args.console_loopback_retries))
        elif args.console_check or args.console_preview or args.console_once:
            console_probe(args.profile, args.address, args.guest,
                          args.console_check or args.console_preview or args.console_once,
                          local_only=bool(args.console_check), public_only=bool(args.console_preview))
        elif args.native_join or args.native_join_start:
            trial_join(args.profile, args.address, args.guest, args.native_join or args.native_join_start,
                       seed=bool(args.native_join_start))
        elif initial or requested:
            publish_native(args.profile, args.address, args.guest, initial or requested,
                           reply_only=bool(requested),
                           local_destination=bool(args.native_lan_party or args.native_lan_reply),
                           fill_unused=bool(args.native_fill_reply),
                           local_slots_only=bool(args.native_local_slots_reply))
        elif args.publish or args.solo_host or watch:
            publish(args.profile, args.address, args.guest, args.publish or args.solo_host or watch,
                    solo_host=bool(args.solo_host or watch), watch=bool(watch),
                    reply_only=bool(args.reply_once), repeat_lan=bool(args.same_lan))
        else:
            print(build(args.profile, args.address, args.guest).name)
    except (ValueError, OSError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "Profil inaccessible ou jeu sans réponse.")


if __name__ == "__main__":
    main()
