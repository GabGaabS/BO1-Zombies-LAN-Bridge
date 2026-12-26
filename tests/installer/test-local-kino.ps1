#requires -Version 7.0
# Offline. The launcher sees a fake process, fake sockets and a fake Python probe.
$ErrorActionPreference = 'Stop'
$tool = Join-Path $PSScriptRoot '..\..\tools\Start-T5ZRLocalKino.ps1'
$fake = @{ State = 'free'; Started = 0; Stopped = 0; Calls = 0; Result = 0 }

function Test-Path { $true }
function Get-Command {}
function New-Item {}
function Start-Process([string]$FilePath, [string]$WorkingDirectory, [string]$ArgumentList, [string]$WindowStyle, [switch]$PassThru) {
    $fake.Started++
    $fake.Server = $ArgumentList
    $p = [pscustomobject]@{ Id = 42; HasExited = $false }
    $p | Add-Member ScriptMethod WaitForExit { $this.HasExited }
    $p | Add-Member ScriptMethod Kill { $fake.Stopped++; $this.HasExited = $true }
    $p | Add-Member ScriptMethod Dispose {}
    $p
}
function Get-NetUDPEndpoint([int]$OwningProcess) {
    if (!$OwningProcess) {
        if ($fake.State -eq 'busy') { [pscustomobject]@{ LocalPort = 28963 } }
        return
    }
    if ($OwningProcess -ne 42) { throw 'Unexpected PID' }
    $address = if ($fake.State -eq 'wildcard') { '0.0.0.0' } else { '127.0.0.1' }
    [pscustomobject]@{ LocalPort = 28963; LocalAddress = $address; OwningProcess = 42 }
    if ($fake.State -eq 'extra') {
        [pscustomobject]@{ LocalPort = 3075; LocalAddress = '172.20.1.1'; OwningProcess = 42 }
    }
    if ($fake.State -eq 'native') {
        [pscustomobject]@{ LocalPort = 3075; LocalAddress = '0.0.0.0'; OwningProcess = 42 }
    }
}
function python {
    $fake.Calls++
    $fake.Args = $args
    Set-Variable -Scope 1 -Name LASTEXITCODE -Value $fake.Result
}
function Assert-KinoError([hashtable]$Options, [string]$Expected) {
    try { $null = & $tool @Options }
    catch {
        if ($_.Exception.Message -notmatch $Expected) { throw }
        return
    }
    throw "Expected $Expected"
}

$local = & $tool -Check
$waiting = & $tool -Check -WaitForPlayer
if ($waiting.Python[-1] -ne '--wait-for-player' -or $waiting.Python -contains '--send-once') { throw 'Wrong player wait mode' }
$one = & $tool -Check -PS5 192.168.10.2/24 -SendOnce
$observation = & $tool -Check -PS5 192.168.10.2/24 -SendOnce -ObserveFollowup
$window = & $tool -Check -PS5 192.168.10.2/24 -LobbyWindow
$windowWaiting = & $tool -Check -PS5 192.168.10.2/24 -LobbyWindow -WaitForPlayer
$control = & $tool -Check -LocalJoinControl
foreach ($preview in @($window, $windowWaiting)) {
    if ($preview.Python.Count -ne 8 -or $preview.Python[2] -ne '--server-log' -or
        $preview.Python[3] -ne (Join-Path $preview.Profile 'main\console.log') -or
        ($preview.Python[4..7] -join ' ') -ne '--wait-for-player --ps5 192.168.10.2/24 --lobby-window') {
        throw 'Lobby window must wait for one player exactly once'
    }
}
if ($control.Python.Count -ne 5 -or $control.Python[2] -ne '--server-log' -or
    $control.Python[3] -ne (Join-Path $control.Profile 'main\console.log') -or
    $control.Python[4] -ne '--local-join-control' -or $fake.Started -or $fake.Calls) {
    throw 'Wrong local join control preview'
}
if ($one.Python -contains '--observe-followup' -or $observation.Python[-1] -ne '--observe-followup') {
    throw 'Followup must be opt-in'
}
Assert-KinoError @{ ObserveFollowup = $true } 'SendOnce'
if ($local.Profile -eq $one.Profile -or $local.Profile -notmatch '\.lan-bridge-local\\t5zr_loop_' -or
    $local.Arguments -notlike '*-dedicated -lan +set fs_homepath*' -or
    $local.Arguments -notlike '*+set net_ip 127.0.0.1 +set net_port 28963 *' -or
    $local.Python.Count -ne 4 -or $local.Python[2] -ne '--server-log' -or
    $local.Python[3] -ne (Join-Path $local.Profile 'main\console.log') -or $fake.Started) { throw 'Unsafe preview' }
Assert-KinoError @{ PS5 = '192.168.10.2/24' } 'ensemble'
Assert-KinoError @{ SendOnce = $true } 'ensemble'
Assert-KinoError @{ PS5 = '192.168.1.999/24'; SendOnce = $true } 'IPv4'
Assert-KinoError @{ LobbyWindow = $true } 'ensemble'
Assert-KinoError @{ LobbyWindow = $true; PS5 = '8.8.8.8/24' } 'IPv4'
Assert-KinoError @{ LobbyWindow = $true; PS5 = '192.168.10.2/24'; SendOnce = $true } 'LobbyWindow'
Assert-KinoError @{ LobbyWindow = $true; PS5 = '192.168.10.2/24'; ObserveFollowup = $true } 'LobbyWindow'
Assert-KinoError @{ LocalJoinControl = $true; PS5 = '192.168.10.2/24' } 'LocalJoinControl'
foreach ($switchName in @('SendOnce', 'ObserveFollowup', 'LobbyWindow', 'WaitForPlayer')) {
    $options = @{ LocalJoinControl = $true }
    $options[$switchName] = $true
    Assert-KinoError $options 'LocalJoinControl'
}
foreach ($switchName in @('LocalJoinControl', 'SendOnce', 'ObserveFollowup', 'LobbyWindow', 'WaitForPlayer')) {
    $options = @{ Campaign = $true }
    $options[$switchName] = $true
    Assert-KinoError $options 'Campaign'
}
foreach ($bad in @('', '192.168.10.2', '172.16.0.1/11', '192.168.10.2/15', '10.0.0.1/7',
                   '172.32.0.1/12', '127.0.0.1/24', '8.8.8.8/24', '192.168.10.2/31',
                   '192.168.10.0/24', '192.168.10.255/24', '10.0.0.3/30', '10.0.0.4/30')) {
    Assert-KinoError @{ Campaign = $true; PS5 = $bad } 'IPv4'
}
$campaign = & $tool -Check -Campaign
if ($campaign.PS5 -or $campaign.Mode -ne 'Campaign' -or $campaign.MinimumPlayers -ne 3) {
    throw 'Wrong PC-only campaign preview'
}
foreach ($good in @('10.0.0.1/8', '172.16.10.1/12', '192.168.10.2/16', '192.168.10.2/30')) {
    $preview = & $tool -Check -Campaign -PS5 $good
    if (!$preview.PS5 -or $preview.MinimumPlayers -ne 3 -or $preview.Server -ne '127.0.0.1:28963' -or
        ($preview | ConvertTo-Json) -match 'lan-bridge-local|[A-Za-z]:\\|192\.168\.|172\.16\.|10\.0\.') {
        throw 'Unexpected public campaign preview'
    }
}
if ($fake.Started -or $fake.Calls) { throw 'Campaign preview or rejected arguments started the game' }
$fake.State = 'busy'
Assert-KinoError @{} 'déjà utilisé'
if ($fake.Started) { throw 'Launched before validation' }
$fake.State = 'wildcard'
Assert-KinoError @{} 'boucle locale'
if ($fake.Stopped -ne 1 -or $fake.Calls) { throw 'Wrong bind did not abort' }
$fake.State = 'free'
$fake.Result = 1
Assert-KinoError @{} 'code 1'
if ($fake.Stopped -ne 2 -or $fake.Args.Count -ne 4) { throw 'Failed probe cleanup' }
$fake.Result = 0
& $tool -PS5 192.168.10.2/24 -SendOnce
if ($fake.Stopped -ne 3 -or $fake.Calls -ne 2 -or
    ($fake.Args -join ' ') -notlike '-B *kino.py --server-log *console.log --ps5 192.168.10.2/24 --send-once') { throw 'Wrong probe invocation' }
& $tool -PS5 192.168.10.2/24 -LobbyWindow
if ($fake.Stopped -ne 4 -or $fake.Calls -ne 3 -or
    ($fake.Args -join ' ') -notlike '-B *kino.py --server-log *console.log --wait-for-player --ps5 192.168.10.2/24 --lobby-window') {
    throw 'Wrong lobby window invocation'
}
& $tool -LocalJoinControl
if ($fake.Stopped -ne 5 -or $fake.Calls -ne 4 -or $fake.Server -notlike '*+set sp_minplayers 2 *' -or
    ($fake.Args -join ' ') -notlike '-B *kino.py --server-log *console.log --local-join-control') {
    throw 'Wrong local join control invocation'
}
$fake.State = 'extra'
$previousLog = $null
foreach ($opts in @(@{ Campaign = $true }, @{ Campaign = $true; PS5 = '192.168.10.2/24' })) {
    $notice = & $tool @opts 6>&1 3>&1 | Out-String
    if ($notice -match 'lan-bridge-local|[A-Za-z]:\\|172\.20\.1\.1|192\.168\.10\.2') {
        throw 'Private address or path in the campaign output'
    }
    $expected = '-B *campaign.py --live --server-log *\main\console.log'
    if ($opts.PS5) { $expected += ' --ps5 192.168.10.2/24' }
    if (($fake.Args -join ' ') -notlike $expected -or $fake.Server -notlike '*+set sp_minplayers 3 *' -or
        $fake.Args[4] -eq $previousLog -or $fake.Server -notmatch '\+set fs_homepath "([^"]+)"') {
        throw 'Wrong campaign invocation or reused profile'
    }
    if ($fake.Args[4] -ne (Join-Path $Matches[1] 'main\console.log')) { throw 'Wrong server log' }
    $previousLog = $fake.Args[4]
}
if ($fake.Stopped -ne 7 -or $fake.Calls -ne 6) { throw 'Campaign failed to stop temporary servers' }
Assert-KinoError @{ ConsoleLan = $true } 'ConsoleLan'
Assert-KinoError @{ ConsoleLan = $true; PS5 = '192.168.10.2/23' } 'ConsoleLan'
Assert-KinoError @{ ConsoleLan = $true; PS5 = '192.168.10.2/24'; SendOnce = $true } 'Campaign'
$consoleLan = & $tool -Check -ConsoleLan -PS5 192.168.10.2/24
if ($consoleLan.Mode -ne 'ConsoleLan' -or $consoleLan.MinimumPlayers -ne 3) { throw 'Wrong console preview' }
$null = & $tool -ConsoleLan -PS5 192.168.10.2/24 6>&1 3>&1
if (($fake.Args -join ' ') -notlike '-B *campaign.py --live --server-log *console.log --ps5 192.168.10.2/24 --console-lan' -or
    $fake.Stopped -ne 8 -or $fake.Calls -ne 7) { throw 'Wrong console campaign command' }
Assert-KinoError @{ SessionCheck = $true; PS5 = '192.168.10.2/24' } 'Port de session'
Assert-KinoError @{ SessionCheck = $true; PS5 = '192.168.10.2/24'; ConsoleLan = $true } 'SessionCheck'
$fake.State = 'native'
$null = & $tool -SessionCheck -PS5 192.168.10.2/24 6>&1 3>&1
if (($fake.Args -join ' ') -notlike '-B *route_preview.py --endpoint --ack-address --console-discovery --checksum --broadcast --delay-ms 100 --server-log *console.log --ps5 192.168.10.2/24 --server-session-port 3075' -or
    $fake.Stopped -ne 10 -or $fake.Calls -ne 8) { throw 'Wrong native control command' }
Assert-KinoError @{ ActiveRoundCheck = $true; PS5 = '192.168.10.2/24'; SessionCheck = $true } 'ActiveRoundCheck'
$active = & $tool -Check -ActiveRoundCheck -PS5 192.168.10.2/24
if ($active.MinimumPlayers -ne 1 -or $active.Mode -ne 'ActiveRoundCheck') { throw 'Wrong active preview' }
$null = & $tool -ActiveRoundCheck -PS5 192.168.10.2/24 6>&1 3>&1
if ($fake.Args -notcontains '--active-round' -or $fake.Server -notlike '*+set sp_minplayers 1 *' -or
    $fake.Stopped -ne 11 -or $fake.Calls -ne 9) { throw 'Wrong active round mode' }
Assert-KinoError @{ ActiveRoundCheck = $true; PS5 = '192.168.10.2/24'; WaitingPlayerCheck = $true } 'WaitingPlayerCheck'
Assert-KinoError @{ SessionCheck = $true; PS5 = '192.168.10.2/24'; WaitingPlayerCheck = $true } 'WaitingPlayerCheck'
$waiting = & $tool -Check -WaitingPlayerCheck -PS5 192.168.10.2/24
if ($waiting.MinimumPlayers -ne 3 -or $waiting.Mode -ne 'WaitingPlayerCheck') { throw 'Wrong waiting preview' }
$null = & $tool -WaitingPlayerCheck -PS5 192.168.10.2/24 6>&1 3>&1
if ($fake.Args -notcontains '--waiting-player' -or $fake.Args -contains '--active-round' -or
    $fake.Server -notlike '*+set sp_minplayers 3 *' -or $fake.Stopped -ne 12 -or $fake.Calls -ne 10) {
    throw 'Wrong waiting mode'
}
Write-Host 'Local Kino launcher checks passed (offline).'
