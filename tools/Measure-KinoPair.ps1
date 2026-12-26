#requires -Version 5.1
#requires -RunAsAdministrator
<#
.SYNOPSIS
    Count direct UDP traffic between two private IPv4 addresses on the same /24.
.DESCRIPTION
    Run on each Windows PC, swapping LocalAddress and PeerAddress. The profile
    identifies the local game. Start before discovery or the Friends invitation.
    No ETL or packet contents. Rows are cumulative per adapter. Do not sum rows.
    All UDP ports between these two addresses count, including other programs.
    Broadcasts, loopback and third-party destinations are outside the filter.
    Do not run any other PktMon commands during this short, exclusive test.
    Optional MarkerDirectory must be an empty local directory. Create marker
    files there during the test: seed, after-r, after-y, before-positive,
    after-positive, finish. No file is written by this script.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$LocalAddress,
    [Parameter(Mandatory)][string]$PeerAddress,
    [ValidateSet('Connected','LAN')][string]$Profile = 'Connected',
    [ValidateRange(5,360)][int]$Seconds = 180,
    [string]$MarkerDirectory
)

$ErrorActionPreference = 'Stop'

function Assert-KinoPair([string]$LocalIP, [string]$RemoteIP) {
    foreach ($value in $LocalIP,$RemoteIP) {
        $address = $null
        if ($value -notmatch '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)' -or
            ![ipaddress]::TryParse($value, [ref]$address) -or $address.ToString() -cne $value -or
            $value -match '\.(0|255)$') { throw 'Expected private IPv4 host addresses.' }
    }
    if ($LocalIP -eq $RemoteIP -or ($LocalIP -replace '\.\d+$','') -ne ($RemoteIP -replace '\.\d+$','')) {
        throw 'Two distinct addresses on one private /24 required.'
    }
}

function Get-KinoLocalGame([string]$LocalIP, [string]$RemoteIP, [string]$Mode) {
    $ip = @(Get-NetIPAddress -IPAddress $LocalIP -AddressFamily IPv4 -AddressState Preferred -ErrorAction SilentlyContinue)
    if ($ip.Count -ne 1 -or $ip[0].PrefixLength -ne 24 -or $ip[0].SkipAsSource) {
        throw 'The local LAN interface was not confirmed.'
    }
    if (Get-NetIPAddress -IPAddress $RemoteIP -AddressFamily IPv4 -ErrorAction SilentlyContinue) {
        throw 'PeerAddress must belong to a different machine.'
    }
    $port = if ($Mode -eq 'LAN') {28964} else {28960}
    $ports = @(Get-NetUDPEndpoint -LocalPort $port,3074 -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalAddress -notlike '*:*' })
    if ($ports.Count -ne 2 -or $ports.LocalPort -notcontains 3074 -or $ports.LocalPort -notcontains $port -or
        $ports[0].OwningProcess -ne $ports[1].OwningProcess -or
        @($ports | Where-Object { $_.LocalAddress -ne '0.0.0.0' }).Count) {
        throw 'The selected game must own both expected IPv4 UDP ports.'
    }
    $game = Get-Process -Id $ports[0].OwningProcess
    $suffix = if ($Mode -eq 'LAN') {' \(LAN\)'} else {''}
    if ($game.Name -ne 'plutonium-bootstrapper-win32' -or
        $game.MainWindowTitle -notmatch ('^Plutonium T5 Co-Op \(r\d+\)' + $suffix + '$')) {
        throw 'Expected the selected Plutonium T5 Co-Op profile.'
    }
    return $game
}

function Invoke-KinoMonitor([string[]]$Arguments) {
    $lines = & (Join-Path $system 'pktmon.exe') @Arguments 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'PktMon command failed.' }
    return $lines
}

function Get-KinoFilters {
    return (Invoke-KinoMonitor @('filter','list') | Out-String).Trim()
}

function Test-KinoMonitorActive {
    $sessions = & (Join-Path $system 'logman.exe') query -ets 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Cannot determine session status.' }
    return [bool]($sessions -match '^\s*PktMon(?:\s|$)')
}

function Test-KinoPairFilter([string]$Text, [string]$Name, [string]$LocalIP, [string]$RemoteIP) {
    $ips = [regex]::Matches($Text, '(?<![\d.])(?:\d+\.){3}\d+(?![\d.])')
    return ($ips.Count -eq 2 -and $ips.Value -contains $LocalIP -and $ips.Value -contains $RemoteIP -and
        $Text.Contains($Name) -and [regex]::Matches($Text,'(?i)\bUDP\b').Count -eq 1 -and
        $Text -notmatch '\b(TCP|ICMP|ARP|IPv6)\b')
}

function Read-KinoRows([string]$Kind) {
    $rows = foreach ($line in (Invoke-KinoMonitor @('counters','--type',$Kind))) {
        # Exclude adapter names and numbers, including any digits in the name.
        if ($line -match '(?:^|\s)(\d+)\s+(\d+)\s*\|\s*(\d+)\s+(\d+)\s*$') {
            "$($Matches[1]) $($Matches[2]) | $($Matches[3]) $($Matches[4])"
        } elseif ($line -match '\d\s*\|\s*\d') {
            throw 'Unrecognized counter format.'
        }
    }
    if (!$rows) { return 'none' }
    return ($rows -join ' / ')
}

function Write-KinoSample([string]$Stage) {
    $flow = Read-KinoRows 'flow'
    $drop = Read-KinoRows 'drop'
    "$([DateTime]::UtcNow.ToString('HH:mm:ss.fff')) $Stage flow $flow drop $drop"
}

function Start-KinoPairCounters($Game, [string]$LocalIP, [string]$RemoteIP, [int]$Limit, [string]$Markers) {
    $before = Get-KinoFilters
    if ($before -and ($before -notmatch '^(aucun|pas de filtres?|no (packet )?filters?|none$|vide$)' -or
        $before -match '\d|\r|\n|\bUDP\b|\bTCP\b')) { throw 'Existing or unknown filters. No changes.' }
    if ((Test-KinoMonitorActive) -or (Get-KinoFilters) -cne $before) {
        throw 'Existing monitor or filter change. No changes.'
    }
    $name = 'KinoPair' + [guid]::NewGuid().ToString('N').Substring(0,6)
    $added = $false
    $running = $false
    $mine = $null
    try {
        $null = Invoke-KinoMonitor @('filter','add',$name,'-t','UDP','-i',$LocalIP,$RemoteIP)
        $added = $true
        $candidate = Get-KinoFilters
        if (!(Test-KinoPairFilter $candidate $name $LocalIP $RemoteIP)) {
            throw 'Cannot confirm exclusive UDP filter.'
        }
        $mine = $candidate
        if ((Test-KinoMonitorActive) -or (Get-KinoFilters) -cne $mine -or $Game.HasExited) {
            throw 'State changed before start.'
        }
        $null = Invoke-KinoMonitor @('start','--capture','--comp','nics','--counters-only')
        $running = $true
        $watch = [Diagnostics.Stopwatch]::StartNew()
        'Ready. UTC, stage, per NIC: RX packets bytes | TX packets bytes. No packets saved.'
        Write-KinoSample 'before'
        $done = @{}
        while ($watch.Elapsed.TotalSeconds -lt $Limit -and !$Game.HasExited) {
            if ($Markers -and [IO.File]::Exists((Join-Path $Markers 'finish'))) { break }
            if ((Get-KinoFilters) -cne $mine) { throw 'Filters changed during measurement.' }
            $stage = 'sample'
            if ($Markers) {
                foreach ($marker in 'seed','after-r','after-y','before-positive','after-positive') {
                    if (!$done[$marker] -and [IO.File]::Exists((Join-Path $Markers $marker))) {
                        $done[$marker] = $true
                        $stage = $marker
                        break
                    }
                }
            }
            Write-KinoSample $stage
            Start-Sleep -Milliseconds 750
        }
        Write-KinoSample 'final'
    } finally {
        if ($running) {
            $null = Invoke-KinoMonitor @('stop')
            'Monitor stopped.'
        }
        if ($added) {
            # Some Windows versions support removing only the entire filter list.
            # Never clear a changed list or one that existed before this trial.
            if (!$mine -or (Test-KinoMonitorActive) -or (Get-KinoFilters) -cne $mine) {
                throw 'Cannot confirm filter ownership. Nothing removed. Check PktMon manually.'
            }
            $null = Invoke-KinoMonitor @('filter','remove')
            if ((Get-KinoFilters) -cne $before) { throw 'Could not verify filter cleanup.' }
            'Initial filters restored.'
        }
    }
}

Assert-KinoPair $LocalAddress $PeerAddress
if ($MarkerDirectory) {
    if ($MarkerDirectory -notmatch '^[A-Za-z]:[\\/]') { throw 'Supply an absolute local marker directory.' }
    $MarkerDirectory = [IO.Path]::GetFullPath($MarkerDirectory)
    if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($MarkerDirectory)).DriveType -ne 'Fixed') {
        throw 'Use a local fixed drive for markers.'
    }
    for ($dir = [IO.DirectoryInfo]::new($MarkerDirectory); $null -ne $dir; $dir = $dir.Parent) {
        if (!$dir.Exists -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Missing or redirected marker directory.'
        }
    }
    if ([IO.Directory]::GetFileSystemEntries($MarkerDirectory).Length) { throw 'Use an empty marker directory.' }
}
$system = [Environment]::GetFolderPath('System')
$previousModules = $env:PSModulePath
try {
    $env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + (Join-Path $system 'WindowsPowerShell\v1.0\Modules')
    $game = Get-KinoLocalGame $LocalAddress $PeerAddress $Profile
    Start-KinoPairCounters $game $LocalAddress $PeerAddress $Seconds $MarkerDirectory
} finally {
    $env:PSModulePath = $previousModules
}
