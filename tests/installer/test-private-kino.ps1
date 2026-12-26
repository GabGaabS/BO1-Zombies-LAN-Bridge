#requires -Version 7.0
# Isolated mocks. Python reads a synthetic log and simulates SSH without sockets.
$ErrorActionPreference = 'Stop'
$tool = Join-Path $PSScriptRoot '..\..\tools\Test-T5ZRPrivateKino.ps1'
$state = @{
    Client = [pscustomobject]@{
        Path = Join-Path $env:LOCALAPPDATA 'Plutonium\bin\plutonium-bootstrapper-win32.exe'
        MainWindowTitle = 'Plutonium T5 Co-Op (r1234)'
        HasExited = $false
        Id = 42
        StartTime = [datetime]::UtcNow.AddMinutes(-1)
    }
    Version = 'protocol "3141"'
    Profile = 'fs_game ""'
    Modified = [datetime]::UtcNow
    Owner = 42
}
function Get-Process { $state.Client }
function Get-NetUDPEndpoint {
    $bound = if ($state.Standalone) { 3074,28964 } elseif ($state.Lan) { 3075,28964 } else { 3074,28960 }
    if ($state.BroadcastSocket -and $args -contains '-OwningProcess') { $bound += 17476 }
    foreach ($port in $bound) {
        [pscustomobject]@{ LocalPort = $port; LocalAddress = '0.0.0.0'; OwningProcess = $state.Owner }
    }
}
function Get-Content {
    '----- FS_Startup -----'
    'net_port "28960"'
    $state.Version; $state.Profile; $state.LanLines
}
function Get-Item { [pscustomobject]@{ LastWriteTimeUtc = $state.Modified } }
function Get-NetIPAddress {
    [pscustomobject]@{ IPAddress = '192.168.10.8'; PrefixLength = 24; SkipAsSource = $false; AddressState='Preferred' }
}
function Get-NetIPConfiguration {
    [pscustomobject]@{ NetAdapter=@{Status='Up'}; IPv4DefaultGateway=@{NextHop='192.168.10.1'}; IPv4Address=@(Get-NetIPAddress) }
}
function Get-Command {
    if (!$state.AllowObserver) { throw 'Unexpected execution' }
    if ($args[0] -eq 'ssh.exe') {
        if ($Arguments -notcontains 't5zr-publication-v4/publication.py' -or
            $Arguments -notcontains '--pc-search' -or $Arguments -notcontains '192.168.10.8/24' -or
            $Arguments -contains '--ps5' -or $Arguments -contains '--query-host') {
            throw 'Unexpected SSH parameters for the passive PC search'
        }
        # Replace the SSH command with a local process that only uses stdin and stdout.
        $Arguments[0] = '-c'
        $Arguments[1] = @'
import json
print("CHECK", flush=True)
assert input() == "CLIENT_T5_OK"
print("READY", flush=True)
print(json.dumps({"mode": "pc_search", "broadcast": {"status": "no_pc_search_observed"}}))
'@
    } elseif ($args[0] -ne 'python') { throw 'Unexpected observer' }
    Microsoft.PowerShell.Core\Get-Command python -CommandType Application
}
function Assert-PrivateCheckError([hashtable]$Options, [string]$Expected) {
    try { $null = & $tool @Options }
    catch {
        if ($_.Exception.Message -notmatch $Expected) { throw }
        return
    }
    throw "Expected $Expected"
}
if ((& $tool -Check) -notlike 'Client T5 3141*') { throw 'Expected passive preflight' }
if ((& $tool -ReadBroadcastPort -IsCancelled { $true }) -ne '{"stop":"cancelled"}') {
    throw 'Unexpected launch on cancellation of dvar readback'
}
Assert-PrivateCheckError @{ReadBroadcastPort=$true; RelaySession=$true} 'parameter|paramètre'
Assert-PrivateCheckError @{ReadBroadcastPort=$true; ObserveInvite=$true} 'parameter|paramètre'
$pcSearch = @{ObservePcSearch=$true; DebianHost='lan-bridge'; IsCancelled={ $true }}
if ((& $tool @pcSearch -SshConfig example.conf) -ne '{"stop":"cancelled"}') { throw 'PC search preflight failed.' }
foreach ($option in 'QueryHost','Direct','RelaySession','ObserveFormation','ReadBroadcastPort') {
    Assert-PrivateCheckError ($pcSearch + @{$option=$true}) 'parameter|paramètre'
}
$state.LanLines = @('Binding to 172.16.0.2:3074', 'Bound DW port to 3074')
Assert-PrivateCheckError $pcSearch 'Interface'
$state.LanLines = @()
if ((& $tool -ObserveInvite -Seconds 5 -IsCancelled { $true }) -ne '{"stop":"cancelled"}') {
    throw 'Expected cancellation before starting the observer'
}
$live = @{ ConfirmedKinoLobby=$true; Direct=$true; PS5='192.168.10.2/24'; Players=2 }
if ((& $tool @live -NativeVersion -IsCancelled { $true }) -ne '{"stop":"cancelled"}') {
    throw 'Unexpected launch on cancellation'
}
foreach ($bad in '192.168.10.2/30','192.168.10.0/24','192.168.10.255/24','192.168.10.8/24',
         '8.8.8.8/24','192.168.11.2/24','192.168.10.2/24 extra','192.168.10.2/23') {
    $argsInvalid = $live.Clone()
    $argsInvalid.PS5 = $bad
    Assert-PrivateCheckError $argsInvalid 'IPv4|préfixe|diffusion|distincte'
}
foreach ($count in 0,4) {
    $argsInvalid = $live.Clone()
    $argsInvalid.Players = $count
    Assert-PrivateCheckError $argsInvalid 'Players'
}
Assert-PrivateCheckError @{ConfirmedKinoLobby=$true; NativeVersion=$true; PS5='192.168.10.2/24'} 'Direct'
Assert-PrivateCheckError @{ConfirmedKinoLobby=$true; LocalInterface=$true; PS5='192.168.10.2/24'} 'RelaySession'
Assert-PrivateCheckError @{ConfirmedKinoLobby=$true; ExtendedTrial=$true; PS5='192.168.10.2/24'} 'LocalInterface'
if ((& $tool -ConfirmedKinoLobby -PS5 '192.168.10.2/24' -RelaySession -Headers -LocalInterface -ExtendedTrial -IsCancelled { $true }) -ne '{"stop":"cancelled"}') {
    throw 'Unexpected extended trial on cancellation'
}
if ((& $tool -ConfirmedKinoLobby -PS5 '192.168.10.2/24' -Players 3 -RelaySession -Headers -LocalInterface -IsCancelled { $true }) -ne '{"stop":"cancelled"}') {
    throw 'Unexpected interface relay on cancellation'
}
$state.Profile = 'fs_game "mods/custom"'
Assert-PrivateCheckError @{Check=$true} 'Profil'
$state.Profile = '----- FS_Startup -----'
Assert-PrivateCheckError @{Check=$true} 'Protocole'
$state.Profile = 'fs_game ""'
$before = $env:LOCALAPPDATA
$beforeExe = $state.Client.Path
$testRoot = Join-Path ([IO.Path]::GetTempPath()) ('t5zr-obs-' + [guid]::NewGuid().ToString('N'))
$testDir = Join-Path $testRoot 'Plutonium\storage\t5\main'
$testLog = Join-Path $testDir 'console.log'
try {
    $null = [IO.Directory]::CreateDirectory($testDir)
    [IO.File]::WriteAllText($testLog, [Environment]::NewLine)
    $env:LOCALAPPDATA = $testRoot
    $state.Client.Path = Join-Path $testRoot 'Plutonium\bin\plutonium-bootstrapper-win32.exe'
    $state.AllowObserver = $true
    $state.Signalled = $false
    $ready = {
        $state.Signalled = $true
        [IO.File]::AppendAllText($testLog, 'Accepting incoming party member PLAYER' + [Environment]::NewLine)
    }
    $summary = & $tool -ObserveInvite -Seconds 5 -OnReady $ready
    $row = $summary | ConvertFrom-Json
    if (!$state.Signalled -or $row.mode -ne 'log_only' -or $summary -match 'PLAYER' -or
        $row.client_log.markers -notcontains 'member_accepted') { throw 'Observer not ready or unexpected projection' }
    $readMenu = {
        [IO.File]::AppendAllLines($testLog, [string[]]@(
            'Calling PartyHost_StartParty()',
            'execing default_xboxlive_sp.cfg from fastfile',
            '"systemlink" is: "1^7" default: "0^7"',
            '"splitscreen" is: "0^7" default: "0^7"',
            '"onlinegame" is: "1^7" default: "0^7"',
            '"shortversion" is: "r1234^7" default: "r1234^7"'
        ))
    }
    $row = & $tool -ReadFrontend -Seconds 5 -OnReady $readMenu | ConvertFrom-Json
    if ($row.mode -cne 'log_only' -or $row.client_log.frontend_mode -cne 'mixed' -or
        $row.client_log.markers -notcontains 'online_config' -or $row.client_log.markers -contains 'member_accepted') {
        throw 'Unexpected menu mode or stale invitation'
    }
    $state.Signalled = $false
    $summary = & $tool -ObserveInvite -OnReady $ready -IsCancelled { $state.Signalled }
    if (!$state.Signalled -or $summary -ne '{"stop":"cancelled"}') { throw 'Expected live cancellation' }
    $readback = {
        [IO.File]::AppendAllLines($testLog, [string[]]@(
            '"net_port" is: "28960^7" default: "3074^7"',
            '  Domain is any integer from 0 to 65535',
            ']net_broadcast_port',
            '"net_broadcast_port" is: "17476^7" default: "0^7"',
            '  Domain is any integer from 0 to 65535',
            '"shortversion" is: "r1234^7" default: "r1234^7"'
        ))
    }
    foreach ($open in @($false, $true)) {
        $state.BroadcastSocket = $open
        $row = & $tool -ReadBroadcastPort -Seconds 5 -OnReady $readback | ConvertFrom-Json
        if ($row.mode -cne 'broadcast_port' -or $row.readback.status -cne 'integer_domain' -or
            $row.readback.port -ne 17476 -or $row.bound_by_t5 -ne $open) {
            throw 'The reported port and the bound socket must remain separate observations'
        }
    }
    $unknown = {
        [IO.File]::AppendAllLines($testLog, [string[]]@(
            '"net_port" is: "28960^7" default: "3074^7"',
            'Unknown command "net_broadcast_port"',
            '"shortversion" is: "r1234^7" default: "r1234^7"'
        ))
    }
    $row = & $tool -ReadBroadcastPort -Seconds 5 -OnReady $unknown | ConvertFrom-Json
    if ($row.readback.status -cne 'unknown_command' -or $null -ne $row.bound_by_t5) {
        throw 'An unknown variable should not trigger a socket check'
    }
    $readSearch = {
        [IO.File]::AppendAllLines($testLog, [string[]]@(
            '"ui_netSource" is: "1^7" default: "1^7"', ']localservers',
            'Unknown command "localservers"', 'PRIVATE', '"shortversion" is: "r1234" default: "r1234"'
        ))
    }
    $summary = & $tool -ObservePcSearch -DebianHost 'offline' -OnReady $readSearch
    $row = $summary | ConvertFrom-Json
    if ($row.pc_control.command -cne 'unknown_command' -or $row.pc_control.source -cne 'nonzero' -or
        $row.broadcast.status -cne 'no_pc_search_observed' -or $summary -match 'PRIVATE') {
        throw 'Missing or unsafe PC search report'
    }
} finally {
    $state.AllowObserver = $false
    $env:LOCALAPPDATA = $before
    $state.Client.Path = $beforeExe
    if ([IO.File]::Exists($testLog)) { [IO.File]::Delete($testLog) }
    while ($testDir.StartsWith($testRoot) -and [IO.Directory]::Exists($testDir)) {
        [IO.Directory]::Delete($testDir)
        if ($testDir -eq $testRoot) { break }
        $testDir = Split-Path -Parent $testDir
    }
}
Assert-PrivateCheckError @{ConfirmedKinoLobby=$true; Headers=$true; PS5='192.168.10.2/24'} 'RelaySession'
Assert-PrivateCheckError @{ConfirmedKinoLobby=$true; Direct=$true; RelaySession=$true; PS5='192.168.10.2/24'} 'Direct'
$state.Owner = 43
Assert-PrivateCheckError @{Check=$true} 'ports'
$state.Owner = 42
$state.Client.HasExited = $true
Assert-PrivateCheckError @{Check=$true} 'ports'
$state.Client.HasExited = $false
$state.Version = 'protocol "3145"'
Assert-PrivateCheckError @{Check=$true} 'Protocole'
$state.Version = 'protocol "3141"'
$state.Modified = $state.Client.StartTime.AddMinutes(-2)
Assert-PrivateCheckError @{Check=$true} 'Protocole'
$state.Modified = [datetime]::UtcNow
Assert-PrivateCheckError @{ConfirmedKinoLobby=$true; PS5='192.168.10.2/24'; LanGamePort=$true} 'LanProfile'
$debian = @{ConfirmedKinoLobby=$true; PS5='192.168.10.2/24'; RelaySession=$true; Headers=$true
            LocalInterface=$true; DebianHost='lan-bridge'; IsCancelled={ $true }}
if ((& $tool @debian -SshConfig example.conf) -ne '{"stop":"cancelled"}') { throw 'SSH preflight failed.' }
Assert-PrivateCheckError ($debian + @{ExtendedTrial=$true}) 'Debian'
Assert-PrivateCheckError ($debian + @{LanProfile='kino_lan_test'}) 'Debian'
Assert-PrivateCheckError ($debian + @{Players=2}) 'Debian'
Assert-PrivateCheckError ($debian + @{SshConfig='..\file'}) 'SshConfig'
$publication = @{ConfirmedKinoLobby=$true; PS5='192.168.10.2/24'; ObservePublication=$true
                 DebianHost='lan-bridge'; Players=2; IsCancelled={ $true }}
if ((& $tool @publication) -ne '{"stop":"cancelled"}') { throw 'Passive publication preflight failed.' }
if ((& $tool @publication -QueryHost) -ne '{"stop":"cancelled"}') { throw 'Public query preflight failed.' }
Assert-PrivateCheckError ($publication + @{Direct=$true}) 'parameter|paramètre'
Assert-PrivateCheckError ($publication + @{RelaySession=$true}) 'parameter|paramètre'
$formation = @{ObserveFormation=$true; PS5='192.168.10.2/24'; DebianHost='lan-bridge'; IsCancelled={ $true }}
if ((& $tool @formation -SshConfig example.conf) -ne '{"stop":"cancelled"}') { throw 'Formation preflight failed.' }
foreach ($option in 'QueryHost','Direct','RelaySession','ConfirmedKinoLobby','ObservePublication') {
    Assert-PrivateCheckError ($formation + @{$option=$true}) 'parameter|paramètre'
}
Assert-PrivateCheckError ($formation + @{Players=1}) 'parameter|paramètre'
$state.Client.MainWindowTitle += ' (LAN)'
Assert-PrivateCheckError @{Check=$true} 'connecté'
$lanOptions = @{ConfirmedKinoLobby=$true; PS5='192.168.10.2/24'; LocalInterface=$true; Headers=$true
                RelaySession=$true; LanProfile='kino_lan_test'; IsCancelled={ $true }}
Assert-PrivateCheckError $lanOptions 'ports'
$state.Lan = $true
$state.LanLines = @('net_port "28964"','Bound DW port to 3074')
Assert-PrivateCheckError $lanOptions 'profil LAN'
$menuOptions = @{ReadFrontend=$true; LanProfile='kino_lan_test'; IsCancelled={ $true }}
Assert-PrivateCheckError $menuOptions 'ports'
$state.Standalone = $true
if ((& $tool @menuOptions) -ne '{"stop":"cancelled"}') { throw 'Standalone LAN observer preflight failed.' }
Assert-PrivateCheckError $lanOptions 'ports'
$state.Standalone = $false
$state.LanLines = @('net_port "28964"','Bound DW port to 3075')
if ((& $tool @lanOptions) -ne '{"stop":"cancelled"}') { throw 'LAN preflight failed.' }
if ((& $tool @lanOptions -LanGamePort) -ne '{"stop":"cancelled"}') { throw 'LAN game port preflight failed.' }
if ((& $tool -ReadLanSettings -LanProfile kino_lan_test -IsCancelled { $true }) -ne '{"stop":"cancelled"}') {
    throw 'The settings check must honor cancellation before network activity.'
}
if ((& $tool -ReadFrontend -LanProfile kino_lan_test -IsCancelled { $true }) -ne '{"stop":"cancelled"}') {
    throw 'The menu check must honor cancellation.'
}
Assert-PrivateCheckError @{ReadFrontend=$true; LanProfile='..\other'} 'LanProfile'
Assert-PrivateCheckError @{ReadFrontend=$true; RelaySession=$true} 'parameter|paramètre'
$lanOptions.ExtendedTrial = $true
Assert-PrivateCheckError $lanOptions 'contrôle court'
Write-Host 'Private Kino launcher checks passed (offline).'
