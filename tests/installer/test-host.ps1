# No live process, log file or network access. The script runs with these local mocks.
$ErrorActionPreference = 'Stop'
$tool = Join-Path $PSScriptRoot '..\..\tools\Get-T5ZRHost.ps1'
$appData = $env:LOCALAPPDATA
$env:LOCALAPPDATA = $PSScriptRoot

function New-TestAdapter([string]$Address) {
    [pscustomobject]@{
        NetAdapter = @{ Status = 'Up' }
        IPv4DefaultGateway = @{ NextHop = '192.168.8.1' }
        IPv4Address = @([pscustomobject]@{ IPAddress = $Address; AddressState = 'Preferred'; SkipAsSource = $false })
    }
}
function Get-Process([string]$Name) {
    if ($Name -ne 'plutonium-bootstrapper-win32') { throw 'Unexpected process request' }
    $fake.Processes
}
function Get-Item([string]$LiteralPath) {
    if ($LiteralPath -ne $fake.LogPath) { throw 'Unexpected log path' }
    [pscustomobject]@{ LastWriteTimeUtc = $fake.Modified }
}
function Get-Content([string]$LiteralPath, [int]$Tail) {
    if ($LiteralPath -ne $fake.LogPath -or $Tail -lt 10000 -or $Tail -gt 18000) { throw 'Unexpected read' }
    $fake.Lines
}
function Get-NetUDPEndpoint([int]$LocalPort, [int]$OwningProcess) {
    $fake.Bindings | Where-Object { $_.LocalPort -eq $LocalPort -and $_.OwningProcess -eq $OwningProcess }
}
function Get-NetIPConfiguration { $fake.Interfaces }
function Assert-HostError([string]$Reason, [hashtable]$Options = @{}) {
    try { $null = & $tool @Options }
    catch {
        if ($_.Exception.Message -notmatch $Reason) { throw }
        return
    }
    throw "Expected an error matching $Reason"
}
function Assert-HostResult([string]$Address, [string]$Mod, [hashtable]$Options = @{}) {
    $output = @(& $tool @Options)
    if ($output.Count -ne 1 -or $output[0] -isnot [pscustomobject] -or
        ($output[0].PSObject.Properties.Name -join ',') -cne 'Address,Port,Command,Mod' -or
        $output[0].Address -cne $Address -or $output[0].Port -isnot [int] -or
        $output[0].Port -ne 29017 -or $output[0].Command -cne "connect ${Address}:29017" -or
        $output[0].Mod -cne $Mod) { throw 'Unexpected host data' }
}

try {
    $start = [datetime]::new(2026, 12, 21, 20, 25, 46, 650, [DateTimeKind]::Local).ToUniversalTime()
    $process = [pscustomobject]@{
        Id = 42; StartTime = $start; MainWindowTitle = 'Plutonium T5 Co-Op (r5369)'
        Path = Join-Path $PSScriptRoot 'Plutonium\bin\plutonium-bootstrapper-win32.exe'
    }
    $header = '----- FS_Startup -----'
    $valid = @($header, '      fs_game "mods/t5zr_lan"', '      net_port "29017"')
    $adapter = New-TestAdapter '192.168.8.12'
    $socket = [pscustomobject]@{ LocalPort = 29017; OwningProcess = 42; LocalAddress = '0.0.0.0' }
    $fake = @{
        LogPath = Join-Path $PSScriptRoot 'Plutonium\storage\t5\main\console.log'
        Processes = $process; Bindings = $socket; Interfaces = $adapter
        Modified = $start.AddSeconds(1)
        Lines = @($header, 'fs_game "mods/old"', 'net_port "28960"') + $valid + @('other "ignored"')
    }
    Assert-HostResult '192.168.8.12' 'mods/t5zr_lan'
    $lanBinding = @('Binding to 192.168.8.12:3074', 'Bound DW port to 3074')
    $other = @('Binding to 172.16.0.2:3074', 'Bound DW port to 3074')
    $fake.Lines = $valid + $lanBinding + $other
    Assert-HostResult '192.168.8.12' 'mods/t5zr_lan'
    $different = & $tool -CheckSessionAddress
    if ($different.SessionAddressMatches -ne $false -or ($different | ConvertTo-Json) -match '172\.16\.') {
        throw 'Session address mismatch lost or leaked.'
    }
    $fake.Lines = $valid + $other + $lanBinding
    if ((& $tool -CheckSessionAddress).SessionAddressMatches -ne $true) { throw 'Last confirmed binding should win.' }
    foreach ($suffix in @('Binding to 192.168.8.12:3074', 'Bound DW port to 3075', 'Binding to 999.0.1.1:3074')) {
        $fake.Lines = $valid + $lanBinding + @($suffix)
        if ($null -ne (& $tool -CheckSessionAddress).SessionAddressMatches) { throw 'Stale binding reused.' }
    }
    $fake.Lines = $valid + $other + $valid
    if ($null -ne (& $tool -CheckSessionAddress).SessionAddressMatches) { throw 'Binding crossed a restart.' }
    $sent = '^2Invite success^7'
    $requested = 'Request for 1 players to join the PRIVATE'
    $accepted = 'Accepting incoming party member PRIVATE'
    $fake.Lines = $valid + @($sent, $requested, $accepted)
    $confirmed = & $tool -CheckSessionAddress
    if ($confirmed.HostInviteSequence -ne 'accepted' -or ($confirmed | ConvertTo-Json) -match 'PRIVATE') {
        throw 'Missing or unsafe invitation evidence.'
    }
    foreach ($reset in 'Party_StopParty()', 'Calling PartyHost_StartParty()', 'Rejecting incoming party member') {
        $fake.Lines = $valid + @($sent, $requested, $reset, $accepted)
        if ((& $tool -CheckSessionAddress).HostInviteSequence -ne 'unobserved') { throw 'Stale invitation.' }
    }
    $fake.Lines = $valid + @($accepted, $requested, $sent)
    if ((& $tool -CheckSessionAddress).HostInviteSequence -ne 'sent') { throw 'Event order lost.' }
    $fake.Lines = $valid + @($header, 'fs_game ""', 'net_port "29017"')
    Assert-HostResult '192.168.8.12' ''
    $fake.Lines = $valid + @($header, 'fs_game ""')
    Assert-HostError 'net_port'
    $fake.Lines = $valid + @($header, 'net_port "29017"')
    Assert-HostError 'fs_game'
    $fake.Lines = @('fs_game ""', 'net_port "29017"')
    Assert-HostError 'FS_Startup'
    # Cold r5369 launch: T5 can open console.log after FS_Startup.
    $opened = 'logfile opened on Mon Dec 21 20:25:46 2026'
    $cold = @($opened, '      fs_game ""', '      net_port "29017"')
    $fake.Lines = $cold
    Assert-HostResult '192.168.8.12' ''
    $fake.Lines = $cold + $valid
    Assert-HostResult '192.168.8.12' 'mods/t5zr_lan'
    $fake.Lines = $cold + @($header, 'fs_game "mods/t5zr_lan"')
    Assert-HostError 'net_port'
    $fake.Lines = $valid + @($opened, 'net_port "29017"')
    Assert-HostError 'fs_game'
    $fake.Lines = $cold + @('fs_game "mods/interrupted')
    Assert-HostError 'fs_game'
    $fake.Lines = $cold + @('net_port "290')
    Assert-HostError 'net_port'
    foreach ($invalidHeader in @(
        'logfile opened on Mon Dec 21 20:25:45 2026',
        'logfile opened on Mon Dec 21 20:25:48 2026',
        'logfile opened on invalid', 'logfile opened'
    )) {
        $fake.Lines = $cold + @($invalidHeader, 'fs_game ""', 'net_port "29017"')
        Assert-HostError 'journal'
        $fake.Lines = @($invalidHeader) + $valid
        Assert-HostError 'journal'
    }
    $fake.Lines = @('logfile opened on invalid') + $cold
    Assert-HostResult '192.168.8.12' ''
    foreach ($value in '0','65536','29017; quit','-2','29017.0') {
        $fake.Lines = @($header, 'fs_game ""', ('net_port "' + $value + '"'))
        Assert-HostError 'net_port'
    }
    $fake.Lines = @($header, 'fs_game "mods/../other"', 'net_port "29017"')
    Assert-HostError 'fs_game'
    $fake.Lines = $valid
    $fake.Modified = $start.AddMinutes(-1)
    Assert-HostError 'journal'
    $fake.Modified = $start.AddSeconds(1)
    $process.MainWindowTitle = 'Plutonium T5 Multiplayer (r5369)'
    Assert-HostError 'Co-Op'
    $process.MainWindowTitle = 'Plutonium T5 Co-Op (r5369)'
    $validExe = $process.Path
    $process.Path = Join-Path $PSScriptRoot 'other\plutonium-bootstrapper-win32.exe'
    Assert-HostError 'Co-Op'
    $process.Path = $validExe
    $fake.Processes = @($process, $process)
    Assert-HostError 'Co-Op'
    $fake.Processes = $process
    $socket.OwningProcess = 13
    Assert-HostError 'port UDP'
    $socket.OwningProcess = 42
    $socket.LocalPort = 3074
    Assert-HostError 'port UDP'
    $socket.LocalPort = 29017
    $socket.LocalAddress = '127.0.0.1'
    Assert-HostError 'IPv4'
    $socket.LocalAddress = '0.0.0.0'
    $vpn = New-TestAdapter '10.20.30.40'
    $fake.Interfaces = @($adapter, $vpn)
    Assert-HostError 'Plusieurs IPv4'
    Assert-HostResult '10.20.30.40' 'mods/t5zr_lan' @{ HostAddress = '10.20.30.40' }
    foreach ($invalid in '10.20.30.40; quit','192.168.8.55','') {
        Assert-HostError 'IPv4' @{ HostAddress = $invalid }
    }
    $socket.LocalAddress = '192.168.8.12'
    Assert-HostResult '192.168.8.12' 'mods/t5zr_lan'
    Assert-HostError 'IPv4' @{ HostAddress = '10.20.30.40' }
    $socket.LocalAddress = '0.0.0.0'
    $adapter.NetAdapter.Status = 'Down'
    $vpn.IPv4DefaultGateway = $null
    $fake.Interfaces += @((New-TestAdapter '172.15.1.1'), (New-TestAdapter '172.32.1.1'), (New-TestAdapter '169.254.1.2'))
    Assert-HostError 'IPv4'
    $vpn.IPv4DefaultGateway = @{ NextHop = '0.0.0.0' }
    Assert-HostError 'IPv4'
    $fake.Interfaces += New-TestAdapter '172.31.5.12'
    Assert-HostResult '172.31.5.12' 'mods/t5zr_lan'
    Write-Host 'T5 host diagnostics tests passed.'
} finally {
    $env:LOCALAPPDATA = $appData
}
