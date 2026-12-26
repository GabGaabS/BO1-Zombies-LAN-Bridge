"""Package a generated T5 party menu and its guest settings for Windows."""

from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import re
import sys
from zipfile import ZIP_DEFLATED, ZipFile


HERE = Path(__file__).resolve().parent
if __package__:
    from ..party_events import PATTERNS
else:
    sys.path.insert(0, str(HERE.parent))
    from party_events import PATTERNS


REPORT = (
    "ui_list_opened", "ui_refresh_requested", "ui_selection_changed",
    "ui_refresh_extra_input", "browser_ping", "browser_listed", "browser_filtered",
    "ui_confirmation_requested", "ui_confirm_pressed", "connect_party_called",
    "potential_host_set", "join_attempt", "room_query_prepared", "party_reply_timeout",
    "join_received", "host_join_request", "member_join_received", "wrong_netcode",
    "already_running", "join_refused", "session_error", "address_pending", "secure_socket_wait",
    "secure_socket_timeout", "session_established", "host_start", "session_create_requested",
    "host_unreachable", "empty_endpoint_reported",
    "address_error", "mod_mismatch", "joined_lobby", "direct_reply", "mod_info_received",
    "session_id_rejected", "session_reset_received", "member_accepted", "member_rejected",
)


def report_rules():
    # Only the fixed labels are printed. The game log is never part of a command.
    rules = []
    for label in REPORT:
        pattern = PATTERNS[label].pattern.decode("ascii").replace("'", "''").replace("%", "%%")
        if any(c in pattern for c in '"\r\n'):
            raise ValueError("Unsupported CMD report pattern")
        rules.append(f"'{pattern}' {{'{label}'}}")
    return ";".join(rules)


def journal_tool(launcher):
    """Make a standalone reader that cannot fall through to the game launcher."""
    header = """@echo off
setlocal DisableDelayedExpansion
cd /d "%SystemRoot%\\System32" || exit /b 1
echo Lecture locale des journaux de test. Aucun envoi.
echo Les copies completes restent dans %%LOCALAPPDATA%%\\T5ZR-Kino
echo Garde les fichiers .log prives.
set "KINO_LEGACY=1"
echo.
echo Ancien essai avec connect
call :readlog
set "KINO_LEGACY=0"
echo.
echo Nouvel essai avec le menu LAN
call :readlog
echo.
echo report_unavailable indique un journal absent ou inaccessible.
pause
exit /b 0

:readlog
set "KINO_EXPORT=0"
call :report
if errorlevel 1 exit /b 1
set "KINO_EXPORT=1"
call :report
exit /b %errorlevel%
"""
    report = launcher[launcher.index("\n:report\n"):]
    return "\r\n".join((header + report).splitlines() + [""]).encode("ascii")


def with_sync(launcher, sync):
    # Keep the existing offline distribution and its --check/--report paths offline.
    modes = 'if /i "%~2"=="--legacy" set "KINO_LEGACY=1"'
    guard = 'if not "%~1"=="" if "%KINO_VERIF%"=="0" exit /b 2'
    start = '  "Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList $argsT5 -WindowStyle Normal;"'
    if any(launcher.count(token) != 1 for token in (modes, guard, start)):
        raise ValueError("Unexpected portable launcher")
    launcher = launcher.replace(modes, (
        'set "KINO_LOCAL_ONLY=0"\n'
        'if /i "%~2"=="--local-only" exit /b 2\n'
        'if /i "%~1"=="--local-only" if not "%~2"=="" exit /b 2\n'
        'if /i "%~1"=="--local-only" set "KINO_LOCAL_ONLY=1"\n' + modes
    ))
    launcher = launcher.replace(guard, 'if "%KINO_LOCAL_ONLY%"=="0" ' + guard)
    return launcher.replace(start, (
        '  "if($env:KINO_LOCAL_ONLY -eq \'1\'){" ^\n'
        '  " Write-Host \'Essai local. Aucun envoi de journal au Debian.\';" ^\n'
        f'{start} ^\n'
        '  " exit 0};" ^\n'
        '  " $sync=Join-Path $src \'Kino-Sync.cmd\'; Assert-KinoPath $sync;" ^\n'
        f'  " if((Get-KinoDigest $sync) -ne \'{sha256(sync).hexdigest()}\'){{throw \'Kino-Sync.cmd invalide.\'}};" ^\n'
        '  " Write-Host \'Ce profil envoie son journal BO1 complet au Debian pendant le test.\';" ^\n'
        '  " $child=Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList $argsT5 -WindowStyle Normal -PassThru;" ^\n'
        '  " & $sync --session ([IO.Path]::GetFileName($homeTest)) $child.Id; exit $LASTEXITCODE;"'
    ))


def build_pack(dest: Path, zone: bytes, bindings: bytes, configs: dict[str, bytes], *,
               sync=None, with_counter=False):
    """Create a new archive. The guest does not need the Python generator."""
    if not zone.startswith(b"IWffu100\xd9\x01\x00\x00") or not bindings:
        raise ValueError("Missing T5 zone or launcher bindings")
    for name in configs:
        if not re.fullmatch(r"zr[a-z0-9_]+\.cfg", name) or name == "zrinit.cfg":
            raise ValueError("Expected distinct zr*.cfg filenames")

    desc = (HERE / "description.txt").read_bytes()
    launcher = (HERE / "portable.cmd").read_text(encoding="ascii")
    launcher = launcher.replace("__ZONE__", sha256(zone).hexdigest())
    launcher = launcher.replace("__DESC__", sha256(desc).hexdigest())
    launcher = launcher.replace("__REPORT__", report_rules())
    if sync is not None:
        launcher = with_sync(launcher, sync)
    # Store bytes outside the command line so config text cannot become shell syntax.
    files = {"zrinit.cfg": bindings, **configs}
    records = [f"::CFG {key} {b64encode(value).decode('ascii')}" for key, value in files.items()]
    launcher = launcher.replace("__COUNT__", str(len(records)))
    content = "\r\n".join([*launcher.splitlines(), *records, ""]).encode("ascii")
    with ZipFile(dest, "x", ZIP_DEFLATED) as archive:
        scripts = {}
        if sync is not None:
            archive.writestr("Kino-Sync.cmd", sync)
            scripts = {"Kino-Associer.cmd": "pair.cmd", "Kino-Envoyer.cmd": "send.cmd"}
        if with_counter or sync is not None:
            scripts["Kino-Compteur.cmd"] = "Kino-Compteur.cmd"
        for name, template in scripts.items():
            body = (HERE / template).read_text(encoding="ascii").replace("\n", "\r\n")
            archive.writestr(name, body.encode("ascii"))
        archive.writestr("Kino-Portable.cmd", content)
        archive.writestr("Kino-Journal.cmd", journal_tool(launcher))
        archive.writestr("description.txt", desc)
        archive.writestr("mod.ff", zone)
