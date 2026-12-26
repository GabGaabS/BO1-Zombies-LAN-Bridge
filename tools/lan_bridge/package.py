#!/usr/bin/env python3
"""Package only the standalone LAN diagnostic tools, their tests and documentation."""

import argparse
import hashlib
from pathlib import Path
import sys
import zipfile


FILES = (
    "LICENSE",
    "LICENSE-MITNC",
    "README.md",
    "docs/RESULTATS.md",
    "docs/mesures-udp.csv",
    "docs/REPRODUCE.md",
    "docs/PORTS.md",
    "docs/EARLIER-TESTS.md",
    "tools/Measure-KinoPair.ps1",
    "tests/installer/test-measure-kinopair.ps1",
    "LAN-Amis.cmd",
    "Kino-LAN.cmd",
    "Kino-Party.cmd",
    "Kino-PC.cmd",
    "tools/Start-KinoSessionNetwork.ps1",
    "tools/lan_bridge/lan_menu/build.py",
    "tools/lan_bridge/lan_menu/description.txt",
    "tools/lan_bridge/lan_menu/host_transport.py",
    "tools/lan_bridge/lan_menu/Kino-Compteur.cmd",
    "tools/lan_bridge/lan_menu/portable.cmd",
    "tools/lan_bridge/lan_menu/portable.py",
    "tools/lan_bridge/lan_menu/run.py",
    "tools/lan_bridge/lan_menu/select_host.cmd",
    "tools/lan_bridge/lan_menu/select_host.py",
    "tools/lan_bridge/lan_menu/status.py",
    "tests/lan_bridge/test_lan_menu.py",
    "tests/lan_bridge/test_lan_menu_status.py",
    "tests/lan_bridge/test_console_party.py",
    "tests/lan_bridge/test_native_selector.py",
    "tests/lan_bridge/test_select_host.py",
    "tests/lan_bridge/test_wsl_watch.py",
    "tools/Get-T5ZRHost.ps1",
    "tools/Show-T5ZRHost.ps1",
    "tests/installer/test-host.ps1",
    "tests/installer/test-host-panel.ps1",
    "tools/Start-T5ZRLocalKino.ps1",
    "tools/Test-T5ZRPrivateKino.ps1",
    "tools/Test-T5ZRLocalGuest.ps1",
    "tests/installer/test-local-kino.ps1",
    "tests/installer/test-private-kino.ps1",
    "tests/installer/test-local-guest.ps1",
    "tools/lan_bridge/capture.py",
    "tools/lan_bridge/relay.py",
    "tools/lan_bridge/analyze.py",
    "tools/lan_bridge/discovery.py",
    "tools/lan_bridge/party_codec.py",
    "tools/lan_bridge/party_link.py",
    "tools/lan_bridge/receive_observer.cpp",
    "tools/lan_bridge/connected_listing.py",
    "tools/lan_bridge/connected_party.py",
    "tools/lan_bridge/connected_pc.py",
    "tools/lan_bridge/connected_control.py",
    "tools/lan_bridge/invitation_witness.py",
    "tools/lan_bridge/observe_invitation.py",
    "tests/lan_bridge/test_connected_listing.py",
    "tests/lan_bridge/test_connected_party.py",
    "tests/lan_bridge/test_connected_pc.py",
    "tests/lan_bridge/test_connected_control.py",
    "tests/lan_bridge/test_invitation_witness.py",
    "tests/lan_bridge/test_observe_invitation.py",
    "tests/lan_bridge/test_receive_observer.cpp",
    "tests/lan_bridge/test_party_codec.py",
    "tests/lan_bridge/test_party_link.py",
    "tools/lan_bridge/compare_broadcasts.py",
    "tools/lan_bridge/compat.py",
    "tools/lan_bridge/framed.py",
    "tools/lan_bridge/kino.py",
    "tools/lan_bridge/campaign.py",
    "tools/lan_bridge/lobby.py",
    "tools/lan_bridge/native_route.py",
    "tools/lan_bridge/private_lobby.py",
    "tools/lan_bridge/publication.py",
    "tools/lan_bridge/party_events.py",
    "tools/lan_bridge/zrcheck.cfg",
    "tools/lan_bridge/route_preview.py",
    "tools/lan_bridge/session.py",
    "tools/lan_bridge/check.py",
    "tools/lan_bridge/package.py",
    "docs/lan-bridge-prototype.md",
    "docs/lan-crossplay.md",
    "tests/lan_bridge/test_compat.py",
    "tests/lan_bridge/test_framed.py",
    "tests/lan_bridge/test_framed_trial.py",
    "tests/lan_bridge/test_kino.py",
    "tests/lan_bridge/test_campaign.py",
    "tests/lan_bridge/test_lobby.py",
    "tests/lan_bridge/test_lan_join.py",
    "tests/lan_bridge/test_native_route.py",
    "tests/lan_bridge/test_private_lobby.py",
    "tests/lan_bridge/test_publication.py",
    "tests/lan_bridge/test_party_events.py",
    "tests/lan_bridge/test_route_preview.py",
    "tests/lan_bridge/test_session.py",
    "tests/lan_bridge/test_compare_broadcasts.py",
    "tests/lan_bridge/test_relay.py",
    "tests/lan_bridge/test_capture_analyze.py",
    "tests/lan_bridge/test_check.py",
    "tests/lan_bridge/test_live_capture.py",
    "tests/lan_bridge/test_package.py",
)


def build_package(destination, source_root=None):
    root = Path(source_root or Path(__file__).resolve().parents[2]).resolve()
    sources = [(name, root / name) for name in FILES]
    for name, path in sources:
        if not path.is_file() or path.resolve() != path or not path.is_relative_to(root):
            raise ValueError(f"missing or out-of-tree package source: {name}")
    destination = Path(destination)
    if destination.resolve() in {path.resolve() for _, path in sources}:
        raise ValueError("archive cannot replace a package source")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as output:
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, path in sources:
                archive.write(path, name)
    return hashlib.sha256(destination.read_bytes()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new ZIP file; existing files are refused")
    args = parser.parse_args(argv)
    try:
        digest = build_package(args.output)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"Package failed: {exc}", file=sys.stderr)
        return 1
    print(f"Archive: {args.output.resolve()}")
    print(f"SHA256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
