"""Single loopback settings control for the connected host. Run with -m."""

import argparse
import json
import socket
import subprocess

from . import lobby, observe_invitation


TARGET = ("127.0.0.1", 3074)


def probe(sender):
    """Use only the observer's reserved socket. Never forward a reply."""
    address, port = sender.getsockname()
    if address != TARGET[0] or not 1024 <= port <= 65535 or port in (3074, 28960):
        raise ValueError("Invalid local control source")
    sender.settimeout(2)
    if sender.sendto(lobby.REQUEST, TARGET) != len(lobby.REQUEST):
        raise OSError("Incomplete settings request")
    try:
        packet, source = sender.recvfrom(1025)
    except socket.timeout:
        return "timeout"
    except ConnectionResetError:
        return "port_unreachable"
    if source != TARGET:
        return "other_source"
    return "settings_reply" if lobby.settings_shape(packet) else "other_reply"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--confirm-local-settings", action="store_true", required=True,
                        help="Confirmer le salon connecté à 2/4 et une seule demande locale.")
    parser.parse_args(argv)
    try:
        result = observe_invitation.observe(None, local_probe=probe)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        parser.exit(1, "Contrôle non concluant. Vérifier le client connecté et le compteur.\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
