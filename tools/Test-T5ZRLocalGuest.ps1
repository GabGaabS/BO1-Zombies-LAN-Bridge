#requires -Version 7.0
# Inspect the first direct T5 exchange only. The LAN client must be closed in-game.
[CmdletBinding()]
param(
    [switch]$LaunchGuest,
    [string]$GamePath = "${env:ProgramFiles(x86)}\Steam\steamapps\common\Call of Duty Black Ops"
)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'Plutonium'
$exe = Join-Path $root 'bin\plutonium-bootstrapper-win32.exe'
$hostPort = 28960
$guestPort = 28964
$loop = [Net.IPAddress]::Loopback
$guest = $null
$homeDir = $null
function Assert-T5GuestSocket([int]$Port, $Process) {
    $bindings = @(Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalAddress -notlike '*:*' })
    if ($Process.HasExited -or $bindings.Count -ne 1 -or $bindings[0].OwningProcess -ne $Process.Id -or
        $bindings[0].LocalAddress -notin '127.0.0.1','0.0.0.0') {
        throw "Le port UDP $Port ne correspond pas au client attendu."
    }
}
function Get-T5LocalMessage([byte[]]$Data) {
    if ($Data.Length -ge 4 -and [BitConverter]::ToUInt32($Data, 0) -eq [uint32]::MaxValue) {
        $op = [Text.Encoding]::ASCII.GetString($Data, 4, [math]::Min(16, $Data.Length - 4))
        if ($Data.Length -eq 14 -and $op -ceq 'connectReq') { return 'connectReq' }
        if ($op -cmatch '^connectRes(?:\s|$)') { return 'connectRes' }
        if ($op -cmatch '^disconnect(?:\s|$)') { return 'disconnect' }
        if ($op -cmatch '^getinfo(?:\s|$)') { return 'getinfo' }
        if ($op -cmatch '^infoResponse(?:\s|$)') { return 'infoResponse' }
        return 'other_command'
    }
    if ($Data.Length -ge 2 -and $Data[0] -in (1..6) -and $Data[1] -eq 2) {
        return ('{0:x2}02' -f $Data[0])
    }
    return 'other'
}
function New-T5LocalSocket([int]$PeerPort) {
    $sock = [Net.Sockets.UdpClient]::new([Net.Sockets.AddressFamily]::InterNetwork)
    try {
        $sock.ExclusiveAddressUse = $true
        $sock.Client.Bind([Net.IPEndPoint]::new($loop, 0))
        $sock.Connect($loop, $PeerPort)
        return $sock
    } catch { $sock.Dispose(); throw }
}
if ($GamePath -notmatch '^[A-Za-z]:[\\/]' -or $GamePath -match '[";+\r\n]') {
    throw 'Chemin de jeu local attendu.'
}
if (!$LaunchGuest) {
    [pscustomobject]@{ Type='connect'; HostPort=$hostPort; GuestPort=$guestPort; OnlineInvite=$false }
    return
}
if (!(Test-Path -LiteralPath (Join-Path $GamePath 'BlackOps.exe') -PathType Leaf)) { throw 'BO1 introuvable.' }
$null = & (Join-Path $PSScriptRoot 'Test-T5ZRPrivateKino.ps1') -Check
$owners = @(Get-Process -Name 'plutonium-bootstrapper-win32' | Where-Object {
    $_.Path -eq $exe -and $_.MainWindowTitle -match '^Plutonium T5 Co-Op \(r[0-9]+\)$'
})
if ($owners.Count -ne 1) { throw 'Un hôte en ligne requis.' }
$owner = $owners[0]
Assert-T5GuestSocket $hostPort $owner
if (Get-NetUDPEndpoint -LocalPort $guestPort -ErrorAction SilentlyContinue) { throw 'Port invité occupé.' }
$homeDir = Join-Path (Split-Path -Parent $PSScriptRoot) ('.lan-bridge-local\guest_' + [guid]::NewGuid().ToString('N'))
if ($homeDir -match '[";+\r\n]') { throw 'Chemin du profil invalide.' }
New-Item -ItemType Directory -Path $homeDir | Out-Null
$front = $back = $null
try {
    $front = New-T5LocalSocket $guestPort
    $back = New-T5LocalSocket $hostPort
    $relayPort = $front.Client.LocalEndPoint.Port
    $line = 't5sp "' + $GamePath.TrimEnd('\','/') + '" -lan -name "T5ZR-Guest" +set fs_homepath "' + $homeDir + '"' +
        " +set net_ip 127.0.0.1 +set net_port $guestPort" + ' +set r_fullscreen 0 +set r_mode "1280x720"' +
        ' +set com_maxfps 45 +set cl_allowDownload 0 +connect 127.0.0.1:' + $relayPort
    $guest = Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList $line -PassThru -WindowStyle Normal
    Write-Host "Client LAN de test lancé. Relais local 127.0.0.1:$relayPort."
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $limit = 75
    $sent = 0
    $responses = 0
    $messages = 0
    $reason = 'no_guest_request'
    while ($timer.Elapsed.TotalSeconds -lt $limit -and $messages -lt 24) {
        if ($owner.HasExited) { $reason = 'host_closed'; break }
        if ($guest.HasExited) { $reason = 'guest_closed'; break }
        foreach ($socket in @($front,$back)) {
            if (!$socket.Client.Poll(50000, [Net.Sockets.SelectMode]::SelectRead)) { continue }
            $from = [Net.IPEndPoint]::new($loop,0)
            $data = $socket.Receive([ref]$from)
            $messages++
            $kind = Get-T5LocalMessage $data
            $toHost = $socket -eq $front
            $direction = if ($toHost) { 'guest_to_host' } else { 'host_to_guest' }
            Assert-T5GuestSocket $hostPort $owner
            Assert-T5GuestSocket $guestPort $guest
            if ($timer.Elapsed.TotalSeconds -ge $limit -or $messages -gt 24) { break }
            if ($messages -eq 1) {
                $limit = [math]::Min(75.0, $timer.Elapsed.TotalSeconds + 15)
                $reason = 'unrecognized_request'
            }
            $forward = $false
            if ($toHost -and $kind -eq 'connectReq' -and $sent -lt 8) {
                $null = $back.Send($data, $data.Length)
                $sent++
                $forward = $true
                $reason = 'request_without_reply'
            } elseif (!$toHost -and $sent) {
                $responses++
                $reason = 'host_response'
                if ($kind -eq 'connectRes' -and $data.Length -le 1400) {
                    $null = $front.Send($data, $data.Length)
                    $forward = $true
                }
            }
            Write-Host "$direction type=$kind bytes=$($data.Length) forwarded=$forward"
        }
        if ($responses) { break }
    }
    $guest.Refresh()
    [pscustomobject]@{ Control='direct_connect'; Invitation=$false; Result=$reason; Requests=$sent;
        Responses=$responses; GuestRunning=!$guest.HasExited; HostRunning=!$owner.HasExited;
        SeparateLog=(Test-Path -LiteralPath (Join-Path $homeDir 'main\console.log')) }
} finally {
    if ($null -ne $back) { $back.Dispose() }
    if ($null -ne $front) { $front.Dispose() }
}
