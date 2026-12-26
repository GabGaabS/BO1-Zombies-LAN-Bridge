#requires -Version 5.1
#requires -RunAsAdministrator
# Local Windows diagnostic for one Kino trial. No upload or firewall change.
$ErrorActionPreference = 'Stop'
$guestIP = '__GUEST__'
$hostIP = '__DESKTOP__'
$system = [Environment]::GetFolderPath('System')
$env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + (Join-Path $system 'WindowsPowerShell\v1.0\Modules')
$pm = Join-Path $system 'pktmon.exe'

# __ROUTES_FUNCTION__

function Get-KinoFilterState {
    $current = (& $pm filter list | Out-String).Trim()
    if ($LASTEXITCODE) {throw 'Liste de filtres indisponible.'}
    return $current
}
function Assert-KinoLocalFolder([string]$Path) {
    for ($dir = [IO.DirectoryInfo]::new($Path); $null -ne $dir; $dir = $dir.Parent) {
        if (!$dir.Exists -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Dossier local redirige ou absent.'
        }
    }
}
function Start-KinoRouteCheck {
    if ($guestIP -eq $hostIP -or ($guestIP -replace '\.\d+$','') -ne ($hostIP -replace '\.\d+$','')) {
        throw 'Deux PC distincts du meme LAN requis.'
    }
    foreach ($ip in $guestIP,$hostIP) {
        if ($ip -notmatch '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)' -or
            ([ipaddress]$ip).ToString() -ne $ip -or $ip -match '\.(0|255)$') {throw 'Adresse LAN invalide.'}
    }
    $local = @(Get-NetIPAddress -IPAddress $guestIP -AddressFamily IPv4 -ErrorAction SilentlyContinue)
    if ($local.Count -ne 1 -or $local[0].PrefixLength -ne 24) {throw 'Adresse du portable non confirmee.'}
    $ports = @(Get-NetUDPEndpoint -LocalPort 3074,28964 -ErrorAction SilentlyContinue)
    $owners = @($ports | Select-Object -ExpandProperty OwningProcess -Unique)
    if ($owners.Count -ne 1 -or $ports.LocalPort -notcontains 3074 -or $ports.LocalPort -notcontains 28964) {
        throw 'Les deux ports du jeu ne sont pas lies au meme processus.'
    }
    $game = Get-Process -Id $owners[0]
    if ($game.ProcessName -ne 'plutonium-bootstrapper-win32' -or
        $game.MainWindowTitle -notmatch '^Plutonium T5 Co-Op \(r\d+\) \(LAN\)$') {
        throw 'Fenetre BO1 LAN non confirmee.'
    }
    $before = Get-KinoFilterState
    if ($before -and ($before -notmatch '(?i)aucun|aucune|pas de filtres?|no (packet )?filters?|^none$|^vide$' -or
        $before -match '\d|\bUDP\b|\bTCP\b')) {throw 'Filtres preexistants ou inconnus. Arret.'}
    $sessions = & (Join-Path $system 'logman.exe') query -ets 2>$null
    if ($LASTEXITCODE -ne 0 -or ($sessions -match '^\s*PktMon(?:\s|$)')) {throw 'Diagnostic deja actif ou inaccessible.'}
    $base = [Environment]::GetFolderPath('LocalApplicationData')
    Assert-KinoLocalFolder $base
    $temp = Join-Path $base ('Kino-Trajet-' + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Path $temp
    Assert-KinoLocalFolder $temp
    $etl = Join-Path $temp 'headers.etl'
    $defaultLog = Join-Path $temp 'PktMon.etl'
    $pcap = Join-Path $temp 'headers.pcapng'
    $mine = $before
    $running = $false
    # Some builds write PktMon.etl in the working directory on stop.
    Push-Location -LiteralPath $temp
    try {
        try {
            foreach ($port in 3074,28964) {
                if ((Get-KinoFilterState) -cne $mine) { throw 'Les filtres ont change.' }
                $name = "KinoUDP$port"
                $null = & $pm filter add $name -t UDP -i $guestIP -p $port
                if ($LASTEXITCODE) {throw 'Filtre indisponible.'}
                $next = Get-KinoFilterState
                if (!$next.Contains($name)) {throw 'Filtre non confirme.'}
                $mine = $next
            }
            if ((Get-KinoFilterState) -cne $mine -or $game.HasExited) {throw 'Etat du jeu ou des filtres modifie.'}
            # 14 Ethernet + 20 IPv4 + 8 UDP. Never request a full packet.
            $null = & $pm start --capture --comp nics --pkt-size 42 --file-name $etl --file-size 8 --log-mode circular
            if ($LASTEXITCODE) {throw 'PktMon indisponible.'}
            $running = $true
            $clock = [Diagnostics.Stopwatch]::StartNew()
            Write-Host 'Mesure active. Attends le signal pour R. Entree apres la tentative pour terminer.' -ForegroundColor Cyan
            while ($clock.Elapsed.TotalSeconds -lt 82 -and !$game.HasExited) {
                if (![Console]::IsInputRedirected -and [Console]::KeyAvailable -and
                    [Console]::ReadKey($true).Key -eq [ConsoleKey]::Enter) {break}
                Start-Sleep -Milliseconds 200
            }
            foreach ($row in (& $pm counters)) {
                if ($row -match '\d+\s+\d+\s*\|\s*\d+\s+\d+') {
                    Write-Host "Carte reseau, paquets et octets par sens = $($Matches[0])"
                }
            }
        } finally {
            if ($running) {
                $null = & $pm stop
                if ($LASTEXITCODE) {throw 'Arret de PktMon non confirme.'}
            }
            if ($mine -cne $before) {
                if ((Get-KinoFilterState) -cne $mine) {throw 'Filtres modifies par ailleurs. Verifier PktMon.'}
                $null = & $pm filter remove
                if ($LASTEXITCODE -or (Get-KinoFilterState) -cne $before) {throw 'Retour des filtres non confirme.'}
                Write-Host 'Filtres retablis.'
            }
        }
        $logs = @($etl,$defaultLog | Where-Object { [IO.File]::Exists($_) })
        if ($logs.Count -ne 1) {throw 'Trace absente ou ambigue dans le dossier du test.'}
        $null = & $pm etl2pcap $logs[0] --out $pcap
        if ($LASTEXITCODE -or ![IO.File]::Exists($pcap)) {throw 'Conversion indisponible.'}
        Read-KinoRoutes $pcap $guestIP $hostIP
    } finally {
        Pop-Location
        Assert-KinoLocalFolder $temp
        foreach ($file in $etl,$defaultLog,$pcap) {
            if ([IO.File]::Exists($file)) { Remove-Item -LiteralPath $file -Force }
        }
        [IO.Directory]::Delete($temp, $false)
        Write-Host 'Dossier temporaire du test supprime.'
    }
}

Push-Location -LiteralPath $system
try {
    Start-KinoRouteCheck
} finally {
    Pop-Location
}
