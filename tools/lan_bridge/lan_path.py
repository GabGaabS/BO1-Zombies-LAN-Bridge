"""Optional Debian receiver. The only possible server is its local SSH peer."""

import argparse
import ipaddress
import json
import os
import select
import sys

if __package__:
    from . import compat, discovery, kino, route_preview
else:
    import compat
    import discovery
    import kino
    import route_preview


def ssh_peer(device, connection):
    source, _, destination, _ = connection.split()
    pc, linux = map(ipaddress.IPv4Address, (source, destination))
    if (device.ip.is_loopback or not 24 <= device.network.prefixlen <= 30
            or len({pc, linux, device.ip}) != 3 or any(
                ip not in device.network or ip in (device.network.network_address, device.network.broadcast_address)
                for ip in (pc, linux))):
        raise ValueError("private peers required")
    return str(pc)


def check_empty():
    print("CHECK", flush=True)
    if not select.select([sys.stdin], [], [], 2)[0] or sys.stdin.readline().strip() != "KINO_EMPTY_3141":
        raise ValueError("host changed")
    return discovery.INFO_RESPONSE + b"\\".join(
        word for pair in kino.PUBLIC_KINO.items() for word in pair)


def receive(device, port):
    address = ssh_peer(device, os.environ.get("SSH_CONNECTION", ""))
    peer = kino.check_route(device)
    reference = check_empty()
    return route_preview.endpoint_window(
        device, peer, discovery.T5_PROTOCOL, reference, True, port,
        host_check=check_empty, session_host=address)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ps5", type=compat.lan_interface, required=True)
    parser.add_argument("--port", type=int, choices=(3074, 3075), required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(receive(args.ps5, args.port)), flush=True)
    except (ValueError, EOFError, OSError):
        sys.exit("Contrôle du trajet LAN indisponible.")
