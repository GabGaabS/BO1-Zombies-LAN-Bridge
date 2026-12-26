#requires -Version 7.0
# Diagnostic Kino sur un serveur dédié temporaire. Le client T5 peut rester ouvert.
[CmdletBinding()]
param(
    [string]$GamePath = "${env:ProgramFiles(x86)}\Steam\steamapps\common\Call of Duty Black Ops",
    [string]$PlutoniumPath = "$env:LOCALAPPDATA\Plutonium",
    [string]$PS5,
    [switch]$WaitForPlayer,
    [switch]$SendOnce,
    [switch]$ObserveFollowup,
    [switch]$LobbyWindow,
    [switch]$LocalJoinControl,
    [switch]$Campaign,
    [switch]$ConsoleLan,
    [switch]$SessionCheck,
    [switch]$WaitingPlayerCheck,
    [switch]$ActiveRoundCheck,
    [switch]$Check
)
$ErrorActionPreference = 'Stop'
$hasPS5 = $PSBoundParameters.ContainsKey('PS5')
if ($ActiveRoundCheck -or $WaitingPlayerCheck) {
    if ($SessionCheck -or ($ActiveRoundCheck -and $WaitingPlayerCheck)) {
        throw 'Choisir un seul mode parmi -SessionCheck, -WaitingPlayerCheck et -ActiveRoundCheck.'
    }
    $SessionCheck = $true
}
if ($SessionCheck -and ($ConsoleLan -or $Campaign)) { throw 'Utilise -SessionCheck seul avec -PS5.' }
if ($ConsoleLan -or $SessionCheck) {
    if (!$hasPS5 -or $PS5 -notmatch '/(2[4-9]|30)\z') {
        throw 'Pour -ConsoleLan ou -SessionCheck, indique -PS5 avec son IPv4 et un préfixe de /24 à /30.'
    }
    $Campaign = $true
}
if ($Campaign -and ($LocalJoinControl -or $SendOnce -or $ObserveFollowup -or $LobbyWindow -or $WaitForPlayer)) {
    throw 'Utilise -Campaign seul ou avec -PS5 IPv4/préfixe. Ajoute -Check pour un aperçu.'
}
if ($LocalJoinControl -and ($hasPS5 -or $SendOnce -or $ObserveFollowup -or $LobbyWindow -or $WaitForPlayer)) {
    throw 'Utilise -LocalJoinControl seul pour le contrôle local, sans PS5 ni attente de joueur.'
}
if ($LobbyWindow -and ($SendOnce -or $ObserveFollowup)) {
    throw 'Le mode expérimental -LobbyWindow exclut -SendOnce et -ObserveFollowup.'
}
if (!$Campaign -and $hasPS5 -ne ($SendOnce -or $LobbyWindow)) {
    throw 'Indique ensemble -PS5 IPv4/préfixe et un seul mode, -SendOnce ou -LobbyWindow.'
}
if ($ObserveFollowup -and !$SendOnce) { throw 'Utilise -ObserveFollowup avec -SendOnce uniquement.' }
$probeName = if ($SessionCheck) { 'route_preview.py' } elseif ($Campaign) { 'campaign.py' } else { 'kino.py' }
$probe = Join-Path $PSScriptRoot "lan_bridge\$probeName"
$name = 't5zr_loop_' + [guid]::NewGuid().ToString('N')
$dir = Join-Path (Split-Path -Parent $PSScriptRoot) ".lan-bridge-local\$name"
$probeArgs = @('-B', $probe)
if ($SessionCheck) {
    $probeArgs += @('--endpoint', '--ack-address', '--console-discovery', '--checksum', '--broadcast', '--delay-ms', '100')
    if ($ActiveRoundCheck) { $probeArgs += '--active-round' }
    if ($WaitingPlayerCheck) { $probeArgs += '--waiting-player' }
} elseif ($Campaign) { $probeArgs += '--live' }
$probeArgs += @('--server-log', (Join-Path $dir 'main\console.log'))
if ($LocalJoinControl) { $probeArgs += '--local-join-control' }
if ($WaitForPlayer -or $LobbyWindow) { $probeArgs += '--wait-for-player' }
if ($hasPS5) {
    $ip, $prefix = $PS5 -split '/', 2
    $address = $ip -as [ipaddress]
    $minPrefix = if ($ip -like '10.*') { 8 }
                 elseif ($ip -match '^172\.(1[6-9]|2[0-9]|3[01])\.') { 12 }
                 elseif ($ip -like '192.168.*') { 16 }
                 else { 32 }
    if (!$address -or $ip -ne $address.ToString() -or $prefix -notmatch '\A([89]|[12][0-9]|30)\z' -or
        [int]$prefix -lt $minPrefix) {
        throw 'Indique une IPv4 et un sous-réseau privés, par exemple 192.168.10.2/24.'
    }
    $bits = [long]0
    foreach ($octet in $address.GetAddressBytes()) { $bits = ($bits -shl 8) -bor $octet }
    $hostMask = (1 -shl (32 - [int]$prefix)) - 1
    if (($bits -band $hostMask) -in 0, $hostMask) {
        throw 'Indique une IPv4 de console. Les adresses de réseau et de diffusion sont exclues.'
    }
    $probeArgs += @('--ps5', $PS5)
    if ($ConsoleLan) { $probeArgs += '--console-lan' }
    if ($LobbyWindow) { $probeArgs += '--lobby-window' }
    elseif ($SendOnce) { $probeArgs += '--send-once' }
    if ($ObserveFollowup) { $probeArgs += '--observe-followup' }
}
foreach ($path in @($GamePath, $PlutoniumPath, $dir)) {
    if ($path -notmatch '^[A-Za-z]:[\\/]' -or $path -match '[";+\r\n]') {
        throw 'Utilise des chemins locaux absolus sans caractères de commande.'
    }
}
$game = $GamePath.TrimEnd('\', '/')
if ($game.Length -le 2) { throw 'Indique le dossier du jeu.' }
$exe = Join-Path $PlutoniumPath 'bin\plutonium-bootstrapper-win32.exe'
$minPlayers = if ($ActiveRoundCheck) { 1 } elseif ($Campaign) { 3 } else { 2 }
$line = 't5sp "' + $game + '" -dedicated -lan +set fs_homepath "' + $dir + '"' +
    ' +set net_ip 127.0.0.1 +set net_port 28963 +set sv_hostname "T5ZR-local-test"' +
    " +set sv_maxclients 4 +set sp_minplayers $minPlayers +set sv_allowDownload 0" +
    ' +set g_log "' + $name + '.log" +set sv_mapRotation "map zombie_theater" +map_rotate'
if ($Check) {
    if ($Campaign) {
        $mode = if ($ActiveRoundCheck) { 'ActiveRoundCheck' }
                elseif ($WaitingPlayerCheck) { 'WaitingPlayerCheck' }
                elseif ($SessionCheck) { 'SessionCheck' }
                elseif ($ConsoleLan) { 'ConsoleLan' }
                else { 'Campaign' }
        [pscustomobject]@{ Mode = $mode; PS5 = $hasPS5; MinimumPlayers = $minPlayers; Server = '127.0.0.1:28963' }
        return
    }
    [pscustomobject]@{ Executable = $exe; Arguments = $line; Profile = $dir; Python = $probeArgs }
    return
}

if (!(Test-Path -LiteralPath $exe -PathType Leaf)) {
    if ($Campaign) { throw 'Plutonium introuvable. Vérifie -PlutoniumPath.' }
    throw "Plutonium introuvable dans $PlutoniumPath."
}
if (!(Test-Path -LiteralPath (Join-Path $game 'main') -PathType Container)) {
    if ($Campaign) { throw 'Jeu introuvable. Vérifie -GamePath.' }
    throw "Vérifie -GamePath ($game)."
}
if (!(Test-Path -LiteralPath $probe -PathType Leaf)) { throw "Fichier $probeName introuvable." }
Get-Command python -CommandType Application | Out-Null
if (Get-NetUDPEndpoint | Where-Object LocalPort -eq 28963) { throw 'Le port UDP 28963 est déjà utilisé.' }
New-Item -ItemType Directory -Path $dir | Out-Null
if ($Campaign) {
    Write-Host 'Serveur Kino de test sur 127.0.0.1:28963. Arrêt après 210 s au plus. Une manche peut démarrer avant ce délai.'
}
else { Write-Host "Serveur LAN temporaire sur 127.0.0.1:28963. Journaux dans $dir." }
$guard = $null
$stopAt = [datetime]::UtcNow.AddSeconds(210)
$child = Start-Process -FilePath $exe -WorkingDirectory $PlutoniumPath -ArgumentList $line -WindowStyle Hidden -PassThru
try {
    if ($Campaign) {
        # A question awaiting input must not keep the host alive through another map rotation.
        # Thread jobs share the exact Process object, not a PID that could be reused.
        $guard = Start-ThreadJob -ArgumentList $child,$stopAt -ScriptBlock {
            param($server, $until)
            while (!$server.HasExited -and [datetime]::UtcNow -lt $until) {
                Start-Sleep -Milliseconds 250
            }
            if (!$server.HasExited) { $server.Kill() }
        } -ErrorAction Stop
    }
    $deadline = [datetime]::UtcNow.AddSeconds(35)
    do {
        if ($child.WaitForExit(500)) { throw 'T5 a quitté pendant le démarrage.' }
        $ports = @(Get-NetUDPEndpoint -OwningProcess $child.Id -ErrorAction SilentlyContinue)
        $binding = @($ports | Where-Object LocalPort -eq 28963)
        if ([datetime]::UtcNow -gt $deadline) { throw 'T5 ne répond pas sur le port attendu.' }
        if ($binding.Count -and ($binding.LocalAddress -ne '127.0.0.1')) {
            throw 'T5 écoute hors de la boucle locale sur UDP 28963.'
        }
    } until ($binding.Count)
    # La carte charge encore quand le port s'ouvre.
    if ($child.WaitForExit(9000)) { throw 'T5 a quitté pendant le chargement de Kino.' }
    $ports = @(Get-NetUDPEndpoint -OwningProcess $child.Id)
    $binding = @($ports | Where-Object LocalPort -eq 28963)
    if ($binding.Count -ne 1 -or $binding[0].LocalAddress -ne '127.0.0.1' -or
        $binding[0].OwningProcess -ne $child.Id -or $child.HasExited) {
        throw 'T5 doit écouter uniquement sur la boucle locale pour UDP 28963.'
    }
    foreach ($port in $ports | Where-Object LocalPort -ne 28963) {
        if ($Campaign) { Write-Warning "T5 écoute aussi sur le port UDP $($port.LocalPort)." }
        else { Write-Warning "T5 écoute aussi sur $($port.LocalAddress):$($port.LocalPort) en UDP." }
    }
    if ($SessionCheck) {
        $extra = @($ports | Where-Object { $_.LocalPort -in 3074,3075 -and $_.LocalAddress -in '0.0.0.0','127.0.0.1' })
        if ($extra.Count -ne 1 -or $extra[0].OwningProcess -ne $child.Id -or $child.HasExited) {
            throw 'Port de session du serveur dédié non confirmé.'
        }
        $probeArgs += @('--server-session-port', "$($extra[0].LocalPort)")
        if ($ActiveRoundCheck) { Write-Host 'Manche réelle demandée. Confirme seulement une fois en jeu.' }
        elseif ($WaitingPlayerCheck) { Write-Host 'Confirme seulement si Kino attend encore des joueurs avant la manche.' }
        else { Write-Host "Contrôle de session sur serveur vide. Ne connecte pas le client PC." }
    }
    if ($guard) {
        $startLimit = [datetime]::UtcNow.AddSeconds(3)
        while ($guard.State -eq 'NotStarted' -and [datetime]::UtcNow -lt $startLimit) {
            Start-Sleep -Milliseconds 50
        }
        if ($guard.State -ne 'Running') { throw 'Protection de durée indisponible ou délai atteint.' }
    }
    & python @probeArgs
    if ($LASTEXITCODE -ne 0) { throw "Échec du diagnostic Kino (code $LASTEXITCODE)." }
} finally {
    if (!$child.HasExited) {
        $child.Kill()
        if (!$child.WaitForExit(5000)) { Write-Warning "Vérifie l'arrêt du serveur temporaire $($child.Id)." }
    }
    if ($guard) {
        if (!(Wait-Job -Job $guard -Timeout 2)) { Stop-Job -Job $guard }
        Remove-Job -Job $guard
    }
    $child.Dispose()
}
