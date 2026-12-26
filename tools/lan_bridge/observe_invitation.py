"""Passive Windows invitation witness. Run from the repository root with -m."""

import argparse
import json
import mmap
import os
import socket
import struct
import subprocess
import time

from . import connected_listing, invitation_witness
from .lan_menu.select_host import lan_pair, wait_for_observer


REPORT = struct.Struct("<15I")


def compare(journal, block):
    (version, udp, indicated, dropped, reads, unknown, other_dst, other_src,
     size16, known, mixed, attempts, completed, plain16, errors) = REPORT.unpack(block)
    if version != 1 or known > 1 or mixed > 1 or size16 > reads or plain16 > completed:
        raise ValueError("Mesure Windows absente ou invalide.")
    counts = (udp, indicated, dropped, reads, unknown)
    result = dict(journal, pc=dict(zip(invitation_witness.FIELDS, counts)))
    result["comparison"] = ("ambiguous_route" if other_dst or other_src or mixed
                            else invitation_witness.compare(journal["invitation"], counts))
    result.update(other_destination=other_dst, other_source=other_src, read16=size16,
                  endpoint={"known": bool(known), "mixed": bool(mixed), "attempts": attempts,
                            "completed": completed, "size16": plain16, "errors": errors})
    return result


def session_read(relay, report):
    """Compare only sends on the reserved port with attributed Windows reads."""
    exchange = relay.get("exchange") or {}
    sent = exchange.get("to_pc", [])
    requests = sent.count(16)
    if not requests:
        return "no_16b_request_forwarded"
    pc, endpoint = report["pc"], report["endpoint"]
    observed = report["read16"]
    if (not endpoint["known"] or endpoint["mixed"] or report["other_destination"]
            or report["other_source"] or pc["dropped"] or pc["unattributed"]
            or pc["udp"] != len(sent) or pc["indicated"] != len(sent)
            or observed > requests or pc["reads"] - observed > len(sent) - requests):
        return "inconclusive_counters"
    if not observed:
        return "no_attributed_16b_read"
    if exchange["stage"] == "no_host_reply_observed":
        return "16b_read_without_observed_reply"
    return "16b_read_observed"


def observe(guest, *, local_probe=None, console_relay=False):
    if os.name != "nt":
        raise ValueError("Windows requis.")
    if (guest is None) != (local_probe is not None) or (console_relay and not local_probe):
        raise ValueError("Choisir le témoin local ou un invité.")
    initial = connected_listing.snapshot()
    if local_probe is None:
        local, guest = lan_pair(initial[0], guest)
        if initial[1] != 24:
            raise ValueError("Ce test nécessite le même LAN /24.")
        invitation_witness.begin()
    # This socket only signals shutdown during an invitation. The separate
    # local control also uses it as the exclusive source of one settings query.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as guard:
        guard.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        guard.bind(("127.0.0.1", 0))
        port = guard.getsockname()[1]
        name = f"Local\\BO1-Report-{os.getpid()}-{port}"
        with mmap.mmap(-1, REPORT.size, tagname=name) as mailbox:
            if any(mailbox[:]):
                raise ValueError("Fenêtre de compteurs déjà utilisée.")
            if local_probe is not None:
                end = wait_for_observer(port, connected_control=not console_relay, console_relay=console_relay)
                if connected_listing.snapshot() != initial:
                    raise ValueError("Le jeu a changé avant le contrôle.")
                probe_result = local_probe(guard, end) if console_relay else local_probe(guard)
            else:
                wait_for_observer(port, invitation=(local, guest))
                deadline = time.monotonic() + 75
                start = invitation_witness.begin()
                print("PRÊT · une invitation depuis Amis, sans lancer la carte.", flush=True)
                while time.monotonic() < deadline:
                    time.sleep(0.5)
                    state = invitation_witness.finish(start)["invitation"]
                    if state in ("rejected", "accepted", "ambiguous", "invalidated"):
                        time.sleep(2)
                        break
                journal = invitation_witness.finish(start)
            guard.close()
            for _ in range(100):
                if mailbox[:4] != bytes(4):
                    break
                time.sleep(0.1)
            if connected_listing.snapshot() != initial:
                raise ValueError("Le jeu ou la carte réseau a changé.")
            if local_probe is None:
                return compare(journal, mailbox[:])
            result = compare({"invitation": "unobserved"}, mailbox[:])
            if console_relay:
                return {"relay": probe_result, "control": result["pc"], "read16": result["read16"],
                        "session_read": session_read(probe_result, result),
                        "endpoint": result["endpoint"]}
            return {"probe": probe_result, "control": result["pc"], "endpoint": result["endpoint"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("guest", help="IPv4 privée du portable de test")
    args = parser.parse_args()
    try:
        print(json.dumps(observe(args.guest)))
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "Contrôle non concluant. Vérifier le client connecté, ses ports, le journal et le compteur.\n")
