"""Read-only environment checks for the LAN bridge research tools."""

import argparse
import errno
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import sys


def _available_memory():
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            fields = line.split()
            if fields and fields[0] == "MemAvailable:" and len(fields) == 3:
                return int(fields[1]) * 1024 if fields[2] == "kB" else None
    except (OSError, UnicodeError, ValueError):
        pass
    return None


def _raw_socket_check():
    if platform.system() != "Linux" or not hasattr(socket, "AF_PACKET"):
        return {"status": "unsupported", "detail": "Linux AF_PACKET is unavailable"}
    try:
        # Protocol zero checks permission without subscribing to any packets.
        with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0):
            pass
    except OSError as exc:
        status = "permission_denied" if exc.errno in (errno.EACCES, errno.EPERM) else "error"
        return {"status": status, "errno": exc.errno, "detail": str(exc)}
    return {"status": "allowed", "detail": "Opened and closed; no packets sent or read"}


def _check_bind(port):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.bind(("127.0.0.1", port))
    except OSError as exc:
        return {"address": "127.0.0.1", "port": port, "available": False,
                "errno": exc.errno, "detail": str(exc)}
    return {"address": "127.0.0.1", "port": port, "available": True}


def collect_environment(listen_port=None):
    """Collect local facts only; lack of capture permission is an expected result."""
    if listen_port is not None and (type(listen_port) is not int or not 1 <= listen_port <= 65535):
        raise ValueError("listen_port must be an integer from 1 to 65535")
    try:
        load = list(os.getloadavg())
    except (AttributeError, OSError):
        load = None
    try:
        interfaces = [{"index": index, "name": name} for index, name in socket.if_nameindex()]
    except (AttributeError, OSError):
        interfaces = None
    disk = {"path": str(Path.cwd())}
    try:
        usage = shutil.disk_usage(disk["path"])
        disk.update(total_bytes=usage.total, free_bytes=usage.free)
    except OSError as exc:
        disk["error"] = str(exc)
    result = {
        "mode": "read_only_local_preflight",
        "os": {"system": platform.system(), "release": platform.release()},
        "python": {"version": platform.python_version(), "supported": sys.version_info >= (3, 10)},
        "cpu": {"count": os.cpu_count(), "load_1_5_15_minutes": load},
        "memory": {"available_bytes": _available_memory(), "source": "/proc/meminfo:MemAvailable"},
        "disk": disk,
        "interfaces": interfaces,
        "capture": {"af_packet_available": hasattr(socket, "AF_PACKET"),
                    "raw_socket": _raw_socket_check()},
        "limitations": [
            "No network scan, firewall change, installation or packet transmission was performed.",
            "Capture needs Linux and raw-socket permission for the capture command only.",
            "Relay ports above 1023 normally require no root privileges.",
            "A switch does not normally deliver other devices' unicast traffic to this host.",
            "These checks establish neither game-protocol compatibility nor PS5 connectivity.",
        ],
    }
    if listen_port is not None:
        result["udp_bind"] = _check_bind(listen_port)
        result["limitations"].append(
            "UDP availability was checked momentarily on IPv4 loopback only; "
            "it does not reserve the port or prove LAN binding or firewall reachability.")
    return result


def _port(value):
    try:
        port = int(value)
        if 1 <= port <= 65535:
            return port
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("port must be from 1 to 65535")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen-port", type=_port, help="Temporarily check an IPv4 loopback UDP bind")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = parser.parse_args(argv)
    result = collect_environment(args.listen_port)
    if args.json:
        print(json.dumps(result, ensure_ascii=True, indent=2))
    else:
        print("LAN bridge local preflight (no packets sent)")
        for key in ("os", "python", "cpu", "memory", "disk", "interfaces", "capture", "udp_bind"):
            if key in result:
                print("{}: {}".format(key, json.dumps(result[key], ensure_ascii=True)))
        for limitation in result["limitations"]:
            print("- " + limitation)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
