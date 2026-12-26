# Local diagnostics only. No account data, command line, network probe or game command.
[CmdletBinding()]
param([string]$HostAddress, [switch]$CheckSessionAddress)

$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'Plutonium'
$log = Join-Path $root 'storage\t5\main\console.log'
$exe = Join-Path $root 'bin\plutonium-bootstrapper-win32.exe'
$game = @(Get-Process -Name 'plutonium-bootstrapper-win32' -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -eq $exe -and $_.MainWindowTitle -match '^Plutonium T5 Co-Op \(r[0-9]+\)(?: \(LAN\))?$' })
if ($game.Count -ne 1) { throw 'Ouvre une seule instance de Plutonium T5 Co-Op (Zombies) sur ce PC.' }

# On a cold r5369 launch, logging can begin after FS_Startup. A mod change
# can then start a new section without restarting the process.
try {
    $modified = (Get-Item -LiteralPath $log).LastWriteTimeUtc
    $fields = @(Get-Content -LiteralPath $log -Tail 16000) -match '^\s*(?:----- FS_Startup -----\s*$|logfile opened\b|(?:net_port|fs_game|Binding to|Bound DW port to)\b|(?:\^[0-9])*(?:Calling PartyHost_StartParty|Party_StopParty|Invite success|Request for |Accepting incoming party member|Rejecting incoming party member))'
} catch { throw 'Impossible de lire le journal console.log de T5.' }
$started = $game[0].StartTime.ToUniversalTime()
if ($modified -lt $started) { throw 'Le journal T5 est plus ancien que le jeu ouvert.' }
$section = $false
$currentLog = $true
foreach ($line in $fields) {
    $opening = $line -match '^\s*logfile opened\b'
    if ($opening -or $line.Trim() -eq '----- FS_Startup -----') {
        if ($opening) {
            # T5 records local time to the second. A stale log may still have
            # a recent modification time and contain an old FS_Startup.
            $opened = [datetime]::MinValue
            $style = [Globalization.DateTimeStyles]::AllowWhiteSpaces -bor [Globalization.DateTimeStyles]::AssumeLocal
            $currentLog = ($line -match '^\s*logfile opened on (.+)$') -and
                [datetime]::TryParseExact($Matches[1], 'ddd MMM d HH:mm:ss yyyy', [cultureinfo]::InvariantCulture, $style, [ref]$opened) -and
                $opened.ToUniversalTime() -le $modified -and $opened.ToUniversalTime().AddSeconds(1) -gt $started
        }
        $section = $true
        $port = $null
        $mod = $null
        $pending = $sessionAddress = $null
        $invite = 'unobserved'
    } elseif ($section -and $CheckSessionAddress -and $line -match '^\s*Binding to\b') {
        # T5 can reopen the session socket on a different interface during startup.
        $sessionAddress = $pending = $null
        if ($line -match '^\s*Binding to ((?:[0-9]{1,3}\.){3}[0-9]{1,3}):3074\s*$') {
            $ip = $Matches[1] -as [ipaddress]
            if ($ip -and $ip.ToString() -ceq $Matches[1] -and $Matches[1] -ne '0.0.0.0') {
                $pending = $ip.ToString()
            }
        }
    } elseif ($section -and $CheckSessionAddress -and $line -match '^\s*Bound DW port to\b') {
        $sessionAddress = if ($line -match '^\s*Bound DW port to 3074\s*$') { $pending }
        $pending = $null
    } elseif ($section -and $line -match '^\s*net_port\b') {
        $port = if ($line -match '^\s*net_port\s+"([1-9][0-9]{0,4})"\s*$') { [int]$Matches[1] }
    } elseif ($section -and $line -match '^\s*fs_game\b') {
        $mod = if ($line -match '^\s*fs_game\s+"((?:mods[/\\][a-z0-9_][a-z0-9_ .-]*)?)"\s*$') { $Matches[1].Replace('\', '/') }
    } elseif ($section -and $CheckSessionAddress) {
        # A marker from a previous lobby must not complete the current sequence.
        $event = ($line -replace '\^[0-9]', '').Trim()
        if ($event -match '^(Calling PartyHost_StartParty|Party_StopParty|Rejecting incoming party member)\b') {
            $invite = 'unobserved'
        } elseif ($event -eq 'Invite success') {
            $invite = 'sent'
        } elseif ($invite -eq 'sent' -and $event -match '^Request for [1-4] players to join the\b') {
            $invite = 'requested'
        } elseif ($invite -eq 'requested' -and $event -match '^Accepting incoming party member\b') {
            $invite = 'accepted'
        }
    }
}
if (-not $currentLog) { throw "L'heure d'ouverture du journal T5 ne correspond pas au jeu ouvert." }
if (-not $section) { throw 'Debut du journal T5 ou FS_Startup introuvable.' }
if (-not $port -or $port -gt 65535) { throw 'Le net_port du dernier demarrage T5 est absent ou invalide.' }
if ($null -eq $mod) { throw 'Le fs_game du dernier demarrage T5 est absent ou invalide.' }

try { $bindings = @(Get-NetUDPEndpoint -LocalPort $port -OwningProcess $game[0].Id -ErrorAction SilentlyContinue) }
catch { throw "Impossible de verifier le port UDP $port de T5." }
if (!$bindings.Count) { throw "Le port UDP $port indique par net_port n'est pas ouvert par T5." }
try { $interfaces = Get-NetIPConfiguration }
catch { throw 'Impossible de verifier les cartes reseau du PC.' }

$candidates = @(
    foreach ($nic in $interfaces) {
        if (!$nic.NetAdapter -or $nic.NetAdapter.Status -ne 'Up' -or !$nic.IPv4DefaultGateway) { continue }
        if (!($nic.IPv4DefaultGateway.NextHop -match '^[1-9]')) { continue }
        foreach ($ip in $nic.IPv4Address) {
            if ($ip.AddressState -ne 'Preferred' -or $ip.SkipAsSource) { continue }
            $address = $ip.IPAddress
            if ($address -notmatch '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)') { continue }
            if ($bindings.LocalAddress -notcontains '0.0.0.0' -and $bindings.LocalAddress -notcontains $address) { continue }
            if ($PSBoundParameters.ContainsKey('HostAddress') -and $HostAddress -cne $address) { continue }
            $address
        }
    }
)
if (!$candidates.Count) { throw "Aucune IPv4 privee active avec passerelle ne correspond au port UDP $port de T5." }
if ($candidates.Count -ne 1) { throw 'Plusieurs IPv4 locales possibles. Indique celle du reseau de jeu avec -HostAddress.' }
$result = [pscustomobject]@{
    Address = $candidates[0]
    Port = $port
    Command = "connect $($candidates[0]):$port"
    Mod = $mod
}
if ($CheckSessionAddress) {
    $same = if ($sessionAddress) { $sessionAddress -ceq $candidates[0] }
    $result | Add-Member -NotePropertyName SessionAddressMatches -NotePropertyValue $same
    $result | Add-Member -NotePropertyName HostInviteSequence -NotePropertyValue $invite
}
$result
