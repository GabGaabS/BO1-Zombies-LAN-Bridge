#requires -Version 7.0
# Inspect an already open T5 client. Never starts a match or an invitation.
[CmdletBinding(DefaultParameterSetName='Check')]
param(
    [Parameter(ParameterSetName='Check')][switch]$Check,
    [Parameter(Mandatory, ParameterSetName='Settings')][switch]$ReadLanSettings,
    [Parameter(Mandatory, ParameterSetName='Observe')][switch]$ObserveInvite,
    [Parameter(Mandatory, ParameterSetName='Frontend')][switch]$ReadFrontend,
    [Parameter(Mandatory, ParameterSetName='BroadcastPort')][switch]$ReadBroadcastPort,
    [Parameter(Mandatory, ParameterSetName='PcSearch')][switch]$ObservePcSearch,
    [Parameter(ParameterSetName='BroadcastPort')]
    [Parameter(ParameterSetName='Frontend')]
    [Parameter(ParameterSetName='Observe')][ValidateRange(5,120)][int]$Seconds=60,
    [Parameter(Mandatory, ParameterSetName='Publication')][switch]$ObservePublication,
    [Parameter(Mandatory, ParameterSetName='Formation')][switch]$ObserveFormation,
    [Parameter(ParameterSetName='Publication')][switch]$QueryHost,
    [Parameter(Mandatory, ParameterSetName='Publication')]
    [Parameter(Mandatory, ParameterSetName='Live')][switch]$ConfirmedKinoLobby,
    [Parameter(ParameterSetName='Live')][switch]$RelaySession,
    [Parameter(ParameterSetName='Live')][switch]$Headers,
    [Parameter(ParameterSetName='Live')][switch]$Direct,
    [Parameter(ParameterSetName='Live')][switch]$NativeVersion,
    [Parameter(ParameterSetName='Live')][switch]$LocalInterface,
    [Parameter(ParameterSetName='Live')][switch]$ExtendedTrial,
    [Parameter(ParameterSetName='Live')][switch]$LanGamePort,
    [Parameter(Mandatory, ParameterSetName='PcSearch')]
    [Parameter(Mandatory, ParameterSetName='Formation')]
    [Parameter(Mandatory, ParameterSetName='Publication')]
    [Parameter(ParameterSetName='Live')][ValidatePattern('\A[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}\z')][string]$DebianHost,
    [Parameter(ParameterSetName='PcSearch')]
    [Parameter(ParameterSetName='Formation')]
    [Parameter(ParameterSetName='Publication')]
    [Parameter(ParameterSetName='Live')][ValidatePattern('\A[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}\z')][string]$SshConfig,
    [Parameter(ParameterSetName='Frontend')]
    [Parameter(ParameterSetName='Live')][Parameter(Mandatory, ParameterSetName='Settings')]
    [ValidatePattern('\Akino_lan_[a-z0-9_]{1,48}\z')][string]$LanProfile,
    [Parameter(Mandatory, ParameterSetName='Publication')]
    [Parameter(ParameterSetName='Live')][ValidateRange(1,3)][int]$Players=1,
    [Parameter(Mandatory, ParameterSetName='Formation')]
    [Parameter(Mandatory, ParameterSetName='Publication')]
    [Parameter(Mandatory, ParameterSetName='Live')][string]$PS5,
    [scriptblock]$OnReady,
    [scriptblock]$IsCancelled
)
$ErrorActionPreference = 'Stop'
if ($Direct -and $RelaySession) { throw 'Choisir -Direct ou -RelaySession.' }
if ($Headers -and !$RelaySession) { throw 'Utiliser -Headers avec -RelaySession.' }
if ($NativeVersion -and !$Direct) { throw 'Utiliser -NativeVersion avec -Direct.' }
if ($ExtendedTrial -and !$LocalInterface) { throw 'Utiliser -ExtendedTrial avec -LocalInterface.' }
if ($LanGamePort -and !$LanProfile) { throw 'Utiliser -LanGamePort avec -LanProfile.' }
if ($SshConfig -and !$DebianHost) { throw 'Utiliser -SshConfig avec -DebianHost.' }
if ($PSCmdlet.ParameterSetName -eq 'Publication' -and (!$ObservePublication -or !$ConfirmedKinoLobby)) {
    throw 'Confirmer le salon et le contrôle de publication.'
}
if ($PSCmdlet.ParameterSetName -eq 'Formation') {
    if (!$ObserveFormation) { throw 'Confirmer le contrôle de création du salon.' }
    $Players = 2
}
if ($PSCmdlet.ParameterSetName -eq 'PcSearch' -and !$ObservePcSearch) { throw 'Confirmer la recherche PC.' }
$publicationMode = $ObservePublication -or $ObserveFormation
if ($DebianHost -and !$publicationMode -and !$ObservePcSearch -and (!$LocalInterface -or $ExtendedTrial -or $LanProfile -or $Players -ne 1)) {
    throw 'Le relais Debian nécessite un essai court sur le client connecté à 1/4.'
}
if ($PSCmdlet.ParameterSetName -eq 'Frontend' -and !$ReadFrontend) { throw 'Confirmer la lecture du menu.' }
if ($LanProfile -and !$ReadFrontend -and !$ReadLanSettings -and (!$LocalInterface -or $ExtendedTrial -or $Players -ne 1)) {
    throw "Profil LAN réservé au contrôle court à 1/4 via l’interface locale."
}
if ($LocalInterface -and !($RelaySession -and $Headers)) {
    throw 'Utiliser -LocalInterface avec -RelaySession et -Headers.'
}
if ($PSCmdlet.ParameterSetName -eq 'Live' -and !$ConfirmedKinoLobby) {
    throw 'Confirmer le salon Kino avant le test.'
}
function Get-T5LocalInterface([string]$Console) {
    if ($Console -notmatch '\A(\d{1,3}(?:\.\d{1,3}){3})/(2[4-9]|30)\z') { throw 'IPv4 et préfixe requis.' }
    $peer = $Matches[1]
    $prefix = [int]$Matches[2]
    $ip = $peer -as [ipaddress]
    if (!$ip -or $ip.ToString() -cne $peer -or
        $peer -notmatch '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)') {
        throw 'Indiquer une IPv4 privée de la console.'
    }
    $mask = (0xff -shl (32 - $prefix)) -band 0xff
    $octets = $ip.GetAddressBytes()
    $network = $octets[3] -band $mask
    if (($octets[3] - $network) -in 0,(255 - $mask)) { throw 'Adresse réseau ou diffusion interdite.' }
    $local = @(Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred -ErrorAction Stop)
    if ($local.IPAddress -contains $peer) { throw 'La console doit être distincte du PC.' }
    $candidates = @(
        foreach ($candidate in $local) {
            if ($candidate.SkipAsSource -or $candidate.PrefixLength -ne $prefix) { continue }
            $addr = ([ipaddress]$candidate.IPAddress).GetAddressBytes()
            if ($addr[0] -eq $octets[0] -and $addr[1] -eq $octets[1] -and
                $addr[2] -eq $octets[2] -and ($addr[3] -band $mask) -eq $network) {
                $candidate.IPAddress
            }
        }
    )
    if ($candidates.Count -ne 1) { throw 'Vérifier le préfixe de la PS5 et le réseau du PC.' }
    return $candidates[0]
}
function Get-T5SearchInterface {
    $hostInfo = & (Join-Path $PSScriptRoot 'Get-T5ZRHost.ps1') -CheckSessionAddress
    $local = @(Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred -ErrorAction Stop |
        Where-Object { !$_.SkipAsSource -and $_.IPAddress -ceq $hostInfo.Address })
    if ($local.Count -ne 1 -or $local[0].PrefixLength -notin (24..30) -or $hostInfo.SessionAddressMatches -eq $false) {
        throw 'Interface de découverte T5 non confirmée.'
    }
    return "$($hostInfo.Address)/$($local[0].PrefixLength)"
}
function Assert-T5ClientPorts($Client) {
    $bindings = @(Get-NetUDPEndpoint -LocalPort $sessionPort,$gamePort -ErrorAction Stop |
        Where-Object { $_.LocalAddress -notlike '*:*' })
    if ($Client.HasExited -or $bindings.Count -ne 2 -or
        $bindings.LocalPort -notcontains $sessionPort -or $bindings.LocalPort -notcontains $gamePort -or
        @($bindings | Where-Object { $_.OwningProcess -ne $Client.Id -or $_.LocalAddress -ne '0.0.0.0' }).Count) {
        throw 'Les ports du client T5 ne sont plus confirmés.'
    }
}
$root = Join-Path $env:LOCALAPPDATA 'Plutonium'
$exe = Join-Path $root 'bin\plutonium-bootstrapper-win32.exe'
$sessionPort,$gamePort = 3074,28960
$windowPattern = '^Plutonium T5 Co-Op \(r[0-9]+\)$'
$log = Join-Path $root 'storage\t5\main\console.log'
if ($LanProfile) {
    $sessionPort,$gamePort = 3075,28964
    $windowPattern = '^Plutonium T5 Co-Op \(r[0-9]+\) \(LAN\)$'
    $log = Join-Path (Split-Path -Parent $PSScriptRoot) ".lan-bridge-local\$LanProfile\main\console.log"
}
$game = @(Get-Process -Name 'plutonium-bootstrapper-win32' -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -eq $exe -and $_.MainWindowTitle -match $windowPattern })
if ($game.Count -ne 1) {
    if ($LanProfile) { throw 'Un seul client T5 Co-Op en mode LAN est requis.' }
    throw 'Un seul client T5 Co-Op en mode connecté est requis.'
}
$client = $game[0]
if (!$ReadFrontend -or !$LanProfile) { Assert-T5ClientPorts $client }
$version = $profile = $portLine = $boundLine = $null
foreach ($line in (Get-Content -LiteralPath $log -Tail 16000)) {
    if ($line -match '^\s*(?:logfile opened\b|----- FS_Startup -----)') {
        $version = $profile = $portLine = $boundLine = $null
    } elseif ($line -match '^\s*protocol\b') { $version = $line }
    elseif ($line -match '^\s*net_port\b') { $portLine = $line }
    elseif ($line -match '^\s*Bound DW port to\b') { $boundLine = $line }
    elseif ($line -match '^\s*fs_game\b') { $profile = $line }
}
if ((Get-Item -LiteralPath $log).LastWriteTimeUtc -lt $client.StartTime.ToUniversalTime() -or
    !$version -or $version -notmatch '^\s*protocol\s+"3141"\s*$') {
    throw 'Protocole T5 non confirmé.'
}
if (!$profile -or $profile -notmatch '^\s*fs_game\s+""\s*$') {
    throw 'Profil standard non confirmé. Revenir au menu sans mod chargé.'
}
# A standalone LAN client normally gets 3074. Only use it for the read-only menu check.
if ($ReadFrontend -and $LanProfile) {
    if ($boundLine -match '^\s*Bound DW port to 3074\s*$') { $sessionPort = 3074 }
    Assert-T5ClientPorts $client
}
if ($LanProfile -and ($portLine -notmatch '^\s*net_port\s+"28964"\s*$' -or
                      $boundLine -notmatch "^\s*Bound DW port to $sessionPort\s*$")) {
    throw 'Ports du profil LAN non confirmés.'
}
if (!$publicationMode -and !$ObservePcSearch -and !$ConfirmedKinoLobby -and
    !$ObserveInvite -and !$ReadFrontend -and !$ReadBroadcastPort -and !$ReadLanSettings) {
    Write-Output "Client T5 3141 et ports confirmés. Vérifier le salon privé Kino et le nombre de joueurs à l’écran."
    return
}
if ($ReadLanSettings) {
    $arguments = @('-B', (Join-Path $PSScriptRoot 'lan_bridge\private_lobby.py'), '--read-lan-settings')
    $signal = 'Lecture locale des réglages T5. Aucune action sur la console.'
} elseif ($ObserveInvite -or $ReadFrontend -or $ReadBroadcastPort) {
    $arguments = @('-B', (Join-Path $PSScriptRoot 'lan_bridge\party_events.py'), '--watch-seconds', $Seconds, '--notify-ready')
    if ($ReadFrontend) {
        if ($LanProfile) { $arguments += @('--lan-profile', $LanProfile) }
        $signal = "Journal prêt pendant $Seconds s. Créer le salon Kino puis lire systemlink, splitscreen, onlinegame et shortversion dans ², une commande par ligne sans valeur. Ne pas lancer la partie."
    } elseif ($ReadBroadcastPort) {
        $arguments += '--broadcast-port'
        $signal = "Journal prêt pendant $Seconds s. Dans ² sur le fixe, lire net_port, net_broadcast_port puis shortversion, sans valeur, une commande par ligne."
    } else {
        $signal = "Journal prêt pour une invitation depuis Amis pendant $Seconds s."
    }
} else {
    $interface = if ($ObservePcSearch) { Get-T5SearchInterface } else { Get-T5LocalInterface $PS5 }
    if ($DebianHost) {
        $arguments = @('-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=5')
        if ($SshConfig) { $arguments += @('-F', (Join-Path $HOME ".ssh\$SshConfig")) }
        $arguments += @($DebianHost,'python3','-B','-u')
        if ($publicationMode -or $ObservePcSearch) {
            $arguments += 't5zr-publication-v4/publication.py'
            if ($ObservePcSearch) { $arguments += @('--pc-search', $interface) }
            if ($ObserveFormation) { $arguments += '--formation' }
            if ($QueryHost) { $arguments += '--query-host' }
        } else {
            $arguments += @('t5zr-private-v1/private_lobby.py','--ssh-host')
        }
    } else {
        $arguments = @('-B', (Join-Path $PSScriptRoot 'lan_bridge\private_lobby.py'))
    }
    if (!$ObservePcSearch) { $arguments += @('--ps5', $PS5, '--local', $interface, '--players', $Players) }
    if ($RelaySession) { $arguments += '--relay-session' }
    if ($Direct) { $arguments += '--direct' }
    if ($Headers) { $arguments += '--headers' }
    if ($NativeVersion) { $arguments += '--native-version' }
    if ($LocalInterface) { $arguments += '--local-interface' }
    if ($ExtendedTrial) { $arguments += '--extended-trial' }
    if ($LanProfile) { $arguments += @('--lan-log', $log) }
    if ($LanGamePort) { $arguments += '--lan-game-port' }
    $title = if ($Direct) { 'T5ZR-direct' } elseif ($LanProfile) { 'T5ZR-LAN' } else { 'T5ZR-private' }
    $signal = if ($ObservePcSearch) {
        "Debian et journal prêts pour 40 s. Sur le fixe au menu Zombies, saisir ui_netSource, localservers puis shortversion dans ², une commande par ligne sans valeur. Aucune action sur la Play."
    } elseif ($ObserveFormation) {
        "Debian et journal prêts. Créer le salon privé Kino, inviter le portable via Amis et accepter. À 2/4 sur les deux PC, ouvrir la liste LAN sur PS5 dans les trois minutes. Observer sans rejoindre."
    } elseif ($ObservePublication) {
        "Debian prêt. Sur PS5, ouvrir la liste LAN, actualiser deux fois et observer sans rejoindre. Aucune annonce de la passerelle."
    } elseif ($DebianHost) {
        "Debian prêt. Sur PS5, choisir $title à 1/4 dans la liste LAN."
    } elseif ($NativeVersion) {
        "Prêt. Vérifier si $title apparaît en 3141 dans la liste LAN sans le rejoindre."
    } elseif ($Headers) {
        "Prêt. Sur le PC, saisir shortversion dans la console ² pour tester le journal (facultatif). Puis sur PS5, choisir $title à $Players/4 dans la liste LAN."
    } else { "Prêt. Ouvrir la liste LAN sur la PS5 et choisir $title à $Players/4." }
}
if ($IsCancelled -and (& $IsCancelled)) { return '{"stop":"cancelled"}' }
if ($publicationMode) {
    $detector = Join-Path $PSScriptRoot 'Get-T5ZRHost.ps1'
    $before = & $detector -HostAddress $interface -CheckSessionAddress
    if ($before.SessionAddressMatches -eq $false) {
        Write-Warning "T5 a choisi une autre adresse pour les invitations. Vérifier la carte de jeu."
    }
}
function Start-T5CheckProcess([string]$Program, [string[]]$Arguments) {
    $start = [Diagnostics.ProcessStartInfo]::new((Get-Command $Program -CommandType Application | Select-Object -First 1).Source)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($arg in $Arguments) { $start.ArgumentList.Add($arg) }
    $start.Environment['PYTHONIOENCODING'] = 'utf-8'
    $process = [Diagnostics.Process]::Start($start)
    $null = $process.StandardError.ReadToEndAsync()
    return $process
}
$program = if ($DebianHost) { 'ssh.exe' } else { 'python' }
$worker = Start-T5CheckProcess $program $arguments
$journal = $null
try {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $timeoutMs = if ($ExtendedTrial) { 450000 } elseif ($ObserveFormation) { 225000 } else { 138000 }
    $summary = $null
    $ready = $false
    while ($true) {
        $read = $worker.StandardOutput.ReadLineAsync()
        do {
            if ($IsCancelled -and (& $IsCancelled)) { return '{"stop":"cancelled"}' }
            if ($client.HasExited) { throw 'Le client T5 a quitté.' }
            if ($timer.ElapsedMilliseconds -ge $timeoutMs) { throw 'Délai du contrôle privé dépassé.' }
        } until ($read.Wait(200))
        $line = $read.Result
        if ($null -eq $line) { break }
        if ($line -ceq 'CHECK' -and !$ObserveInvite -and !$ReadBroadcastPort) {
            Assert-T5ClientPorts $client
            if ($ObservePcSearch -and (Get-T5SearchInterface) -cne $interface) {
                throw 'Le réseau de découverte du PC a changé.'
            }
            if (($LocalInterface -or $publicationMode) -and (Get-T5LocalInterface $PS5) -ne $interface) {
                throw 'Le réseau local du PC a changé.'
            }
            $worker.StandardInput.WriteLine('CLIENT_T5_OK')
        } elseif ($line -ceq 'READY' -and !$ready) {
            if ($ObserveFormation -or $ObservePcSearch) {
                # Only this local process reads the journal. Nothing from it is sent over SSH.
                $watch = if ($ObservePcSearch) { '--watch-pc-search' } else { '--watch-formation' }
                $journal = Start-T5CheckProcess 'python' @('-B', (Join-Path $PSScriptRoot 'lan_bridge\party_events.py'), $watch)
                $ack = $journal.StandardOutput.ReadLineAsync()
                if (!$ack.Wait(5000) -or $ack.Result -cne 'READY') { throw 'Journal local indisponible.' }
            }
            $ready = $true
            if ($OnReady) { $null = & $OnReady } else { Write-Host $signal }
        } elseif ($ready -and !$summary -and $line.StartsWith('{')) {
            $summary = $line
        } else { throw 'Réponse de contrôle inattendue.' }
    }
    if (!$worker.WaitForExit(2000) -or $worker.ExitCode -ne 0 -or !$summary) {
        throw 'Contrôle interrompu. Vérifier Python, le journal T5 et la disponibilité du port de découverte.'
    }
    if ($journal) {
        $journal.StandardInput.WriteLine('STOP')
        $journal.StandardInput.Close()
        if (!$journal.WaitForExit(5000) -or $journal.ExitCode -ne 0) { throw 'Contrôle du journal interrompu.' }
        $fresh = $journal.StandardOutput.ReadLine() | ConvertFrom-Json -AsHashtable
        if (!$fresh -or ($ObserveFormation -and $fresh.invitation -cnotin 'unobserved','sent','requested','accepted') -or
            ($ObservePcSearch -and ($fresh.command -cnotin 'incomplete','ambiguous','unknown_command','echo_only' -or
                                    $fresh.source -cnotin 'zero','nonzero','unconfirmed'))) {
            throw 'Bilan du journal inattendu.'
        }
    }
    Assert-T5ClientPorts $client
    if ($ObservePcSearch) {
        $sent = $summary | ConvertFrom-Json -AsHashtable
        if ($sent.mode -cne 'pc_search' -or (Get-T5SearchInterface) -cne $interface) {
            throw 'Bilan de recherche PC ou interface réseau non confirmé.'
        }
        $sent.pc_control = $fresh
        $summary = $sent | ConvertTo-Json -Compress -Depth 6
    }
    if ($ReadBroadcastPort) {
        $portResult = $summary | ConvertFrom-Json -AsHashtable
        if ($portResult.mode -cne 'broadcast_port') { throw 'Bilan de lecture inattendu.' }
        $status = $portResult.readback.status
        if ($status -ceq 'integer_domain') {
            $reported = [int]$portResult.readback.port
            $portResult.bound_by_t5 = $false
            if ($reported -ge 1 -and $reported -le 65535) {
                $portResult.bound_by_t5 = [bool]@(Get-NetUDPEndpoint -OwningProcess $client.Id -ErrorAction Stop |
                    Where-Object { $_.LocalAddress -notlike '*:*' -and $_.LocalPort -eq $reported }).Count
            }
        }
        $summary = $portResult | ConvertTo-Json -Compress -Depth 4
    }
    if ($publicationMode) {
        if ((Get-T5LocalInterface $PS5) -ne $interface) { throw 'Le réseau local du PC a changé.' }
        $after = & $detector -HostAddress $interface -CheckSessionAddress
        $result = $summary | ConvertFrom-Json -AsHashtable
        if ($result.mode -cne 'publication' -or $result.clients -ne $Players -or
            $result.formation -isnot [bool] -or $result.formation -ne [bool]$ObserveFormation) {
            throw 'Bilan de publication inattendu.'
        }
        $result.pc_control = @{
            session_address_before = $before.SessionAddressMatches
            session_address_after = $after.SessionAddressMatches
            invite_before = $before.HostInviteSequence
            invite_after = $after.HostInviteSequence
        }
        if ($ObserveFormation) {
            $result.pc_control.current_window = $fresh
        }
        $summary = $result | ConvertTo-Json -Compress -Depth 8
    }
    Write-Output $summary
} finally {
    foreach ($task in $worker,$journal) {
        if (!$task) { continue }
        if (!$task.HasExited) {
            # Give ssh -T time to signal EOF to the Debian listener before terminating locally.
            try { $task.StandardInput.Close() } catch [System.IO.IOException] {}
            if (!$task.WaitForExit(1200)) {
                try { $task.Kill() } catch [System.InvalidOperationException] {}
                $null = $task.WaitForExit(2000)
            }
        }
        $task.Dispose()
    }
}
