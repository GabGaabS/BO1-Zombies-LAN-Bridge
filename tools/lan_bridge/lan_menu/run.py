"""Launch one isolated BO1 System Link experiment on Windows."""

import argparse
from hashlib import sha256
import ipaddress
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys
import tempfile

if __package__:
    from . import build, status
    from ..party_events import PATTERNS
else:
    import build
    import status
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from party_events import PATTERNS


HERE = Path(__file__).resolve().parent
PROFILES = HERE.parents[2] / ".lan-bridge-local"
MOD = Path("mods/t5zr_link")
SEARCH = Path("mods/t5zr_scan")
PARTY = Path("mods/t5zr_party")
HOST_READBACK = (
    b"sv_running", b"party_iamhost", b"party_playerCount", b"party_lobbyPlayerCount",
    b"party_partyPlayerCount", b"party_privacyStatus", b"party_mapname", b"party_gametype",
    b"g_gametype", b"com_useRawUDP", b"net_noudp", b"net_port", b"party_debug", b"showpackets",
)
PARTY_V2_SHA256 = "15c8d27a9ee3e9cad0b7ac05f6dceaa0637214a9306fad9ffc104bf4f4e1b2be"
GAME = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Call of Duty Black Ops")


def check_folder(path):
    attrs = getattr(path.lstat(), "st_file_attributes", 0)
    if path.is_symlink() or attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Un dossier ou fichier de test est redirigé.")


def ensure_menu(directory, install, *, search_probe=False, party=False):
    """Only the known party v2 menu can be upgraded, after validating both files."""
    expected = {"mod.ff": build.build(search_probe=search_probe, party=party),
                "description.txt": (HERE / "description.txt").read_bytes()}
    if install and not directory.exists():
        directory.mkdir(parents=True)
        for name, content in expected.items():
            with (directory / name).open("xb") as target:
                target.write(content)
    if not directory.is_dir():
        raise ValueError("Mod LAN absent. Utilise --install avant de lancer le jeu.")
    check_folder(directory)
    if set(directory.iterdir()) != {directory / name for name in expected}:
        raise ValueError("Le dossier du menu contient une autre version. Aucun remplacement.")
    for name in ("description.txt", "mod.ff"):
        content = expected[name]
        path = directory / name
        check_folder(path)
        if path.is_file() and path.stat().st_size == len(content) and path.read_bytes() == content:
            continue
        if not (install and party and name == "mod.ff" and directory.parts[-2:] == PARTY.parts
                and path.is_file() and path.stat().st_size == 1536
                and sha256(path.read_bytes()).hexdigest() == PARTY_V2_SHA256):
            raise ValueError("Le mod installé diffère des sources. Aucun remplacement.")
        storage = directory.parent.parent
        check_folder(storage)
        check_folder(directory.parent)
        backup = Path(tempfile.mkdtemp(prefix="t5zr_party-backup-", dir=storage))
        old, staged = backup / "mod.ff", backup / "update.tmp"
        with old.open("xb") as target:
            target.write(path.read_bytes())
        with staged.open("xb") as target:
            target.write(content)
        if (sha256(old.read_bytes()).hexdigest() != PARTY_V2_SHA256 or staged.read_bytes() != content
                or path.read_bytes() != old.read_bytes()):
            raise ValueError("La vérification de la sauvegarde a échoué. Aucun remplacement.")
        staged.replace(path)
        print(f"Menu mis à jour. Sauvegarde dans storage/t5/{backup.name}/mod.ff.")


def profile_files(*, search_probe=False, party=False, from_lobby=False):
    if from_lobby and not party:
        raise ValueError("La recherche depuis le salon nécessite le menu de groupe.")
    bindings = (b'bind F6 "exec zrfront.cfg"\r\nbind F8 "exec zrback.cfg"\r\n'
                b'bind F9 "openmenu t5zr_lan"\r\n')
    configs = {
        "zrfront.cfg": b"logfile 2\r\n" + b"\r\n".join(status.ORDER) + b"\r\n",
        "zrback.cfg": b"xstopparty\r\nreloadmenus\r\nexec zrfront.cfg\r\n",
    }
    if party and search_probe:
        raise ValueError("Choisis un seul profil LAN.")
    if search_probe:
        configs["zrfront.cfg"] += b'ui_lastServerRefresh_0\r\n'
        configs["zrscan.cfg"] = b'unbind F7\r\nexec zrfront.cfg\r\n'
        bindings += b'bind F7 "openmenu t5zr_refresh"\r\n'
    if party:
        configs["zrfront.cfg"] += b"mapname\r\nparty_joinInProgressAllowed\r\nsv_hostname\r\n"
        configs["zrparty.cfg"] = b'bind F5 "openmenu menu_systemlink"\r\n'
        configs["zrlist.cfg"] = b'bind F7 "openmenu t5zr_refresh"\r\nexec zrfront.cfg\r\n'
        configs["zrscan.cfg"] = b'unbind F7\r\nexec zrfront.cfg\r\nui_lastServerRefresh_0\r\n'
        configs["zrback.cfg"] = b'unbind F5\r\nunbind F7\r\n' + configs["zrback.cfg"]
        for marker in ("zrrow.cfg", "zrselect.cfg", "zrjoin.cfg"):
            configs[marker] = b'ui_netSource\r\n'
        if from_lobby:
            # The lobby runs zrfront on open. The browser also reads status on
            # open, refresh and return. None of those reads may reopen it.
            configs["zrread.cfg"] = configs["zrfront.cfg"]
            for name in ("zrlist.cfg", "zrscan.cfg", "zrback.cfg"):
                configs[name] = configs[name].replace(b"exec zrfront.cfg", b"exec zrread.cfg")
            bindings = bindings.replace(b"exec zrfront.cfg", b"exec zrread.cfg")
            configs["zrfront.cfg"] = b"exec zrread.cfg\r\nopenmenu menu_systemlink\r\n"
    return bindings, configs


def prepare_profile(parent, *, search_probe=False, party=False):
    parent.mkdir(exist_ok=True)
    check_folder(parent)
    mod = PARTY if party else SEARCH if search_probe else MOD
    prefix = {PARTY: "kino_lan_party_", SEARCH: "kino_lan_scan_", MOD: "kino_lan_menu_"}[mod]
    profile = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    bindings, configs = profile_files(search_probe=search_probe, party=party)
    if party:
        configs["zrfront.cfg"] += b"\r\n".join(HOST_READBACK) + b"\r\n"
    for folder in (profile / "main", profile / mod):
        folder.mkdir(parents=True)
        (folder / "zrinit.cfg").write_bytes(bindings)
        for name, content in configs.items():
            (folder / name).write_bytes(content)
    (profile / mod / "description.txt").write_bytes((HERE / "description.txt").read_bytes())
    return profile


def command(root, game, profile, *, search_probe=False, party=False):
    if any(c in str(path) for path in (game, profile) for c in '"+;\r\n'):
        raise ValueError("Chemin incompatible avec la console de BO1.")
    return [
        str(root / "bin/plutonium-bootstrapper-win32.exe"), "t5sp", str(game),
        "-lan", "-name", "T5ZR-LAN", "+set", "fs_homepath", str(profile),
        "+set", "fs_game", (PARTY if party else SEARCH if search_probe else MOD).as_posix(),
        "+set", "net_port", "28964",
        "+set", "r_fullscreen", "0", "+set", "r_mode", "1280x720",
        "+set", "com_maxfps", "45", "+set", "cl_allowDownload", "0",
        "+set", "logfile", "2", "+exec", "zrinit.cfg",
    ]


def check_ports():
    for port in (3074, 3075, 28964):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(("127.0.0.1", port))
        except OSError as exc:
            raise ValueError(f"Port UDP {port} indisponible. Ferme BO1 avant l'essai.") from exc


def suspend_wsl(profile, lan, virtual):
    """Keep the unprivileged observer alive until the elevated guard restores WSL."""
    for value in (lan, virtual):
        ip = ipaddress.IPv4Address(value)
        if not any(ip in ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
            raise ValueError("Adresse privée requise.")
    if lan == virtual or not re.fullmatch(r"kino_lan_party_[a-z0-9_]{8}", profile.name):
        raise ValueError("Adresses ou profil invalides.")
    runner = HERE.parents[1] / "Start-KinoSessionNetwork.ps1"
    shell = Path(os.environ["ProgramFiles"]) / "PowerShell/7/pwsh.exe"
    # Validate that the exact card is down before letting T5 choose its address.
    bootstrap = r"""
    $ErrorActionPreference = 'Stop'
    $v = @(Get-NetIPAddress -AddressFamily IPv4 -IPAddress $env:ZR_VIRTUAL)
    if ($v.Count -ne 1) { exit 1 }
    $adapter = Get-NetAdapter -InterfaceIndex $v[0].InterfaceIndex
    if (!$adapter.InterfaceGuid -or $adapter.Status -ne 'Up' -or $adapter.Name -notlike 'vEthernet (WSL*') { exit 1 }
    $params = '-NoProfile -File "' + $env:ZR_GUARD + '" -Profile ' + $env:ZR_PROFILE +
              ' -LanAddress ' + $env:ZR_LAN + ' -VirtualAddress ' + $env:ZR_VIRTUAL
    $guard = Start-Process -FilePath (Join-Path $PSHOME 'pwsh.exe') -ArgumentList $params -Verb RunAs -WindowStyle Hidden -PassThru
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while (!$guard.HasExited -and $timer.Elapsed.TotalSeconds -lt 30) {
        $now = Get-NetAdapter -IncludeHidden | Where-Object { $_.InterfaceGuid -eq $adapter.InterfaceGuid }
        if ($now.Status -eq 'Disabled' -and !$guard.HasExited) {
            [Console]::Out.WriteLine('WSL_DOWN')
            [Console]::Out.Flush()
            break
        }
        Start-Sleep -Milliseconds 250
    }
    if (!$guard.WaitForExit(175000)) { exit 1 }
    for ($i = 0; $i -lt 10; $i++) {
        $now = @(Get-NetAdapter -IncludeHidden | Where-Object { $_.InterfaceGuid -eq $adapter.InterfaceGuid })
        if ($now.Count -eq 1 -and $now[0].Status -eq 'Up') {
            $ips = @(Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $now[0].InterfaceIndex -ErrorAction SilentlyContinue)
            if ($ips | Where-Object { $_.IPAddress -eq $env:ZR_VIRTUAL -and $_.AddressState -eq 'Preferred' }) {
                if ($guard.ExitCode -eq 0) { exit 0 }
                exit 2
            }
        }
        Start-Sleep -Seconds 1
    }
    exit 1
    """
    observer = subprocess.Popen([str(shell), "-NoProfile", "-NonInteractive", "-Command", bootstrap],
                                env=dict(os.environ, ZR_GUARD=str(runner), ZR_PROFILE=profile.name,
                                         ZR_LAN=lan, ZR_VIRTUAL=virtual),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with observer.stdout as stream:
        if stream.readline().strip() != b"WSL_DOWN" or observer.poll() is not None:
            report_wsl(observer)
            raise ValueError("Suspension non confirmée. BO1 reste fermé.")
    return observer


def report_wsl(observer):
    """Wait for a positive adapter readback, not just the end of the game."""
    if observer.poll() is None:
        print("Vérification du rétablissement de WSL en cours.", flush=True)
    try:
        code = observer.wait(timeout=200)
    except subprocess.TimeoutExpired:
        code = 1
    if code in (0, 2):
        print("Carte WSL réactivée et IPv4 initiale confirmée.", flush=True)
        if code == 2:
            print("Les trois ouvertures LAN sur 3074 ne sont pas confirmées.", flush=True)
    else:
        print("Rétablissement non confirmé. Vérifie la carte WSL dans Windows.", flush=True)
    return code == 0


HOST_EVENTS = {
    "session_create_zero": "BO1 a créé la session locale. Sa visibilité reste à vérifier.",
    "session_create_nonzero": "BO1 signale une erreur de création de session.",
    "lan_party_query": "BO1 a reçu la recherche du groupe. Réponse à vérifier sur le LAN.",
    "getinfo_not_host": "BO1 ignore la recherche car ce groupe n’est pas hôte.",
    "room_query_prepared": "BO1 prépare une demande de place. Envoi non confirmé.",
    "party_reply_timeout": "BO1 signale l’expiration du délai de réponse du groupe.",
    "join_received": "Le fixe a reçu joinParty.",
    "host_join_request": "Le fixe a enregistré une demande d’entrée dans le groupe.",
    "member_join_received": "Le fixe a reçu memberJoin. Admission non confirmée.",
    "member_accepted": "Le fixe a accepté un membre. Vérifie le salon sur les deux PC.",
    "member_rejected": "Le fixe a refusé un membre.",
    "wrong_netcode": "Le jeu signale des versions réseau incompatibles.",
    "already_running": "Le jeu indique une partie déjà en cours.",
    "mod_mismatch": "Le jeu signale des mods différents.",
}


def new_host_events(data, seen):
    """Report each stage once per isolated launch, even when the log is polled repeatedly."""
    for line in data.split(b"\n")[:-1]:
        line = re.sub(rb"\^[0-9]", b"", line).strip()
        for key, message in HOST_EVENTS.items():
            if key not in seen and PATTERNS[key].search(line):
                seen.add(key)
                yield message


def watch(client, log, *, search_probe=False, party=False, observer=None):
    if party:
        print("F9 avant Zombies. Sur le fixe, choisis Créer partie. Sur le portable, F5 puis R au signal.")
        print("Vérifie le compteur de la console et le nom du fixe avant de confirmer le salon.")
    elif search_probe:
        print("F9 au menu principal puis F6. Attends la confirmation de la source locale avant F7.")
    else:
        print("Au menu principal, appuie sur F9 avant d'ouvrir Zombies, puis choisis Créer partie.")
    print("F6 relit le groupe. Échap quitte le salon. F8 revient au menu principal.")
    print("Les invitations nécessitent le profil connecté.")
    previous = None
    seen = set()
    restored = None
    while client.poll() is None:
        if observer is not None and restored is None and observer.poll() is not None:
            restored = report_wsl(observer)
        try:
            data = status.read_tail(log)
            current = status.host_report(data) if party else status.status(data)
            if party:
                for message in new_host_events(data, seen):
                    print(message, flush=True)
        except OSError:
            current = status.UNKNOWN
        if current != previous:
            print(current, flush=True)
            previous = current
        try:
            client.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
    print("Client LAN fermé.")
    if observer is not None and restored is None:
        restored = report_wsl(observer)
    return client.returncode or int(restored is False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", help="Installer le menu si absent")
    parser.add_argument("--launch", action="store_true", help="Lancer T5 hors ligne")
    parser.add_argument("--interactive-console", action="store_true",
                        help="Ouvrir la console de Plutonium dans une fenêtre séparée avec --launch --party")
    parser.add_argument("--wsl-start", nargs=2, metavar=("LAN", "WSL"),
                        help="Lancer le salon avec suspension temporaire de la carte WSL (accord Windows)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--search-probe", action="store_true", help="Profil isolé de recherche avec F7")
    mode.add_argument("--party", action="store_true", help="Navigateur LAN expérimental sur profil séparé")
    mode.add_argument("--pack-portable", type=Path, help="Créer un nouveau ZIP du navigateur pour le portable")
    parser.add_argument("--with-counter", action="store_true",
                        help="Inclure Kino-Compteur.cmd dans le ZIP pour lire la dernière recherche en local.")
    parser.add_argument("--from-lobby", action="store_true",
                        help="Pack portable expérimental. Ouvrir la recherche depuis le salon créé sur ce PC.")
    parser.add_argument("--game", type=Path, default=GAME, help="Dossier contenant BlackOps.exe")
    args = parser.parse_args(argv)
    if args.from_lobby and not args.pack_portable:
        parser.error("--from-lobby exige --pack-portable")
    if args.with_counter and not args.pack_portable:
        parser.error("--with-counter exige --pack-portable")
    if args.interactive_console and not (args.launch and args.party):
        parser.error("--interactive-console exige --launch --party")
    if args.wsl_start and not (args.launch and args.party):
        parser.error("--wsl-start exige --launch --party")
    if args.pack_portable:
        if args.install or args.launch:
            parser.error("Le ZIP se prépare sans installation ni lancement.")
        if __package__:
            from .portable import build_pack
        else:
            from portable import build_pack
        build_pack(args.pack_portable, build.build(party=True),
                   *profile_files(party=True, from_lobby=args.from_lobby), with_counter=args.with_counter)
        return 0
    if os.name != "nt":
        parser.error("Le lanceur nécessite Windows.")
    root = Path(os.environ["LOCALAPPDATA"]) / "Plutonium"
    game = args.game.resolve()
    if not (root / "bin/plutonium-bootstrapper-win32.exe").is_file() or not (game / "BlackOps.exe").is_file():
        raise ValueError("Plutonium ou BO1 introuvable. Précise le dossier de BO1 avec --game.")
    storage = root / "storage/t5"
    for path in (root, root / "storage", storage, storage / "mods"):
        if path.exists():
            check_folder(path)
    if args.launch or args.install:
        check_ports()
    mode_args = dict(search_probe=args.search_probe, party=args.party)
    mod = PARTY if args.party else SEARCH if args.search_probe else MOD
    ensure_menu(storage / mod, args.install, **mode_args)
    if not args.launch:
        print("Menu LAN vérifié. Aucun jeu lancé.")
        return 0
    profile = prepare_profile(PROFILES, **mode_args)
    launch = command(root, game, profile, **mode_args)
    observer = None
    if args.party:
        label = "Kino-" + secrets.token_hex(4)
        launch += ["+set", "sv_hostname", label]
        print(f"Profil LAN {profile.name} · {label}", flush=True)
    if args.wsl_start:
        observer = suspend_wsl(profile, *args.wsl_start)
    # Keep the game's own console and its identifiers out of the status display.
    try:
        if args.interactive_console:
            client = subprocess.Popen(launch, cwd=root, creationflags=subprocess.CREATE_NEW_CONSOLE)
        else:
            client = subprocess.Popen(
                launch, cwd=root, creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        return watch(client, profile / mod / "console.log", observer=observer, **mode_args)
    except (OSError, ValueError, KeyboardInterrupt):
        if observer is not None:
            report_wsl(observer)
        raise


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc) if isinstance(exc, ValueError) else "Accès au profil ou au jeu impossible.")
