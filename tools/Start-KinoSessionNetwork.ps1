# BO1 and all network requests run separately, without elevation.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Profile,
    [Parameter(Mandatory)][string]$LanAddress,
    [Parameter(Mandatory)][string]$VirtualAddress,
    [switch]$DiscoveryOnly
)
$ErrorActionPreference = 'Stop'

function Test-KinoLanWindowTitle {
    param([string]$Title)
    return $Title -cin 'Plutonium T5 Co-Op (r5369) (LAN)', 'Plutonium T5 Co-Op (r5417) (LAN)'
}

function Get-KinoSessionCount {
    param([string]$Text, [string]$Address)
    $count = 0
    $pending = $false
    $last = $Text.LastIndexOf([char]10)
    if ($last -lt 0) { return 0 }
    foreach ($line in $Text.Substring(0, $last).Split([char]10)) {
        $event = $line.Trim()
        if ($event -match '^(logfile opened\b|----- FS_Startup -----)') {
            $pending = $false
            $count = 0
        } elseif ($event -match '^Binding to\b') {
            if ($pending) { $count = 0 }
            $pending = $event -ceq "Binding to $($Address):3074"
            if (!$pending) { $count = 0 }
        } elseif ($event -match '^Bound DW port to\b') {
            if ($pending -and $event -ceq 'Bound DW port to 3074') { $count++ }
            else { $count = 0 }
            $pending = $false
        }
    }
    if ($pending) { return 0 }
    return $count
}

function Assert-KinoIdle {
    param([int]$AllowedGameId = -1)
    $busy = @(Get-Process | Where-Object {
        $_.Id -ne $AllowedGameId -and
        $_.ProcessName -match '^(?:vmmem(?:WSL)?|wsl(?:host|relay|g|session)?|docker(?:d| desktop)?|com\.docker\..+|plutonium-bootstrapper.*|blackops(?:mp)?|t5sp)$'
    })
    if ($busy.Count) { throw 'WSL, Docker, une VM ou BO1 est actif. Aucune suspension.' }
}

function Assert-KinoProfile {
    param([string]$Directory)
    for ($d = [IO.DirectoryInfo]::new($Directory); $null -ne $d; $d = $d.Parent) {
        if (!$d.Exists -or ($d.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Dossier de test absent ou redirige.'
        }
    }
}

function Get-KinoAdapter {
    param([object[]]$Interfaces, [object[]]$Addresses, [string]$Lan, [string]$Virtual)
    if ($Lan -eq $Virtual) { throw 'Deux adresses distinctes requises.' }
    foreach ($value in $Lan,$Virtual) {
        $ip = $value -as [ipaddress]
        if (!$ip -or $ip.ToString() -cne $value -or $value -notmatch '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)') {
            throw 'IPv4 locale invalide.'
        }
        $row = @($Addresses | Where-Object { $_.IPAddress -ceq $value })
        if ($row.Count -ne 1 -or $row[0].AddressState -ne 'Preferred' -or $row[0].SkipAsSource) {
            throw 'Adresse absente, ambigue ou inactive.'
        }
        $nic = @($Interfaces | Where-Object { $_.InterfaceIndex -eq $row[0].InterfaceIndex })
        if ($nic.Count -ne 1 -or $nic[0].Status -ne 'Up') { throw 'Carte inactive ou ambigue.' }
        if ($value -eq $Lan) {
            $physical = $nic[0]
            if (!$physical.HardwareInterface) { throw 'Le LAN doit etre sur une carte physique.' }
        } else {
            $wsl = $nic[0]
        }
    }
    if ($wsl.InterfaceIndex -eq $physical.InterfaceIndex -or !$wsl.InterfaceGuid -or
        $wsl.HardwareInterface -ne $false -or
        $wsl.Name -notmatch '^vEthernet \(WSL(?: \((?:Hyper-V firewall|Pare-feu Hyper-V)\))?\)$') {
        throw 'Carte virtuelle WSL non confirmee.'
    }
    return $wsl
}

function Restore-KinoAdapter {
    param($Adapter)
    # Never reselect by index or wildcard, even if Windows reordered adapters.
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        try {
            $current = @(Get-NetAdapter -IncludeHidden | Where-Object { $_.InterfaceGuid -eq $Adapter.InterfaceGuid })
            if ($current.Count -eq 1) {
                if ($current[0].Status -eq 'Up') { return }
                Enable-NetAdapter -InputObject $current[0] -Confirm:$false -ErrorAction Stop
            }
        } catch { }
        Start-Sleep -Seconds 1
    }
    throw 'URGENT : verifier et reactiver la carte WSL dans Windows.'
}

if ($env:OS -ne 'Windows_NT' -or $Profile -cnotmatch '^kino_lan_party_[a-z0-9_]{8}\z') {
    throw 'Profil Windows de test invalide.'
}
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Le controle de carte necessite les droits administrateur.'
}
$windowsModules = Join-Path ([Environment]::GetFolderPath('System')) 'WindowsPowerShell\v1.0\Modules'
$env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $windowsModules
$base = Join-Path (Split-Path -Parent $PSScriptRoot) '.lan-bridge-local'
$directory = Join-Path $base "$Profile\mods\t5zr_party"
$log = Join-Path $directory 'console.log'
Assert-KinoProfile $directory
if (![IO.File]::Exists((Join-Path $directory 'zrinit.cfg')) -or
    [IO.File]::Exists($log) -ne [bool]$DiscoveryOnly) {
    throw 'Le profil ne correspond pas au test demande.'
}
$adapters = @(Get-NetAdapter)
$ipv4 = @(Get-NetIPAddress -AddressFamily IPv4)
$target = Get-KinoAdapter $adapters $ipv4 $LanAddress $VirtualAddress
$lanIndex = ($ipv4 | Where-Object { $_.IPAddress -ceq $LanAddress }).InterfaceIndex
$gateways = @(Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' | Select-Object -ExpandProperty InterfaceIndex)
if ($gateways -notcontains $lanIndex -or $gateways -contains $target.InterfaceIndex) {
    throw 'Passerelle LAN non confirmee ou route par defaut sur WSL.'
}
if ($DiscoveryOnly) {
    $game = @(Get-Process -Name 'plutonium-bootstrapper-win32' | Where-Object {
        Test-KinoLanWindowTitle $_.MainWindowTitle
    })
    if ($game.Count -ne 1) { throw 'Salon LAN unique requis.' }
    $ports = @(Get-NetUDPEndpoint -OwningProcess $game[0].Id | Select-Object -ExpandProperty LocalPort)
    if ($ports -notcontains 3074 -or $ports -notcontains 28964) { throw 'Ports du jeu indisponibles.' }
    $stop = Join-Path $directory 'end-discovery'
    if (Test-Path -LiteralPath $stop) { throw 'Mesure deja terminee.' }
    Assert-KinoIdle -AllowedGameId $game[0].Id
    $timer = [Diagnostics.Stopwatch]::StartNew()
    try {
        Disable-NetAdapter -InputObject $target -Confirm:$false -ErrorAction Stop
        while ($timer.Elapsed.TotalSeconds -lt 80 -and !$game[0].HasExited -and ![IO.File]::Exists($stop)) {
            Start-Sleep -Milliseconds 250
        }
    } finally {
        Restore-KinoAdapter $target
    }
    return
}
Assert-KinoIdle
if (Test-Path -LiteralPath $log) { throw 'Le profil est deja utilise.' }
$timer = [Diagnostics.Stopwatch]::StartNew()
$ready = $false
try {
    Disable-NetAdapter -InputObject $target -Confirm:$false -ErrorAction Stop
    while ($timer.Elapsed.TotalSeconds -lt 150) {
        if ([IO.File]::Exists($log)) {
            Assert-KinoProfile $directory
            if ([IO.File]::GetAttributes($log) -band [IO.FileAttributes]::ReparsePoint) {
                throw 'Journal redirige.'
            }
            $stream = [IO.File]::Open($log, 'Open', 'Read', 'ReadWrite')
            try {
                if ($stream.Length -gt 4MB) { throw 'Journal trop volumineux.' }
                $bytes = [byte[]]::new($stream.Length)
                $n = $stream.Read($bytes, 0, $bytes.Length)
                $text = [Text.Encoding]::ASCII.GetString($bytes, 0, $n)
            } finally { $stream.Dispose() }
            if ((Get-KinoSessionCount $text $LanAddress) -ge 3) {
                $ready = $true
                break
            }
        }
        Start-Sleep -Milliseconds 400
    }
} finally {
    Restore-KinoAdapter $target
}
if (!$ready) { throw 'WSL retabli. Trois ouvertures LAN consecutives non confirmees.' }
Write-Output 'WSL retabli apres trois confirmations LAN sur 3074.'
