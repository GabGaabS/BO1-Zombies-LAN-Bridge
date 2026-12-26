# No administrator privileges, live network, executables, game or files written.
$ErrorActionPreference = 'Stop'
$file = Join-Path $PSScriptRoot '../../tools/Measure-KinoPair.ps1'
$tokens = $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($file, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw $errors[0] }
# Import only the functions under test, never the entry point or executable wrappers.
$names = 'Assert-KinoPair','Get-KinoLocalGame','Get-KinoFilters','Test-KinoPairFilter','Read-KinoRows','Write-KinoSample','Start-KinoPairCounters'
foreach ($name in $names) {
    $item = $ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name}, $true)
    if (!$item) { throw 'Missing function.' }
    . ([scriptblock]::Create($item.Extent.Text))
}
function Assert-Failure([scriptblock]$Action, [string]$Expected) {
    try { $null = & $Action }
    catch {
        if ($_.Exception.Message -notmatch $Expected) { throw }
        return
    }
    throw "Expected $Expected"
}
function Get-NetIPAddress($IPAddress, $AddressFamily, $AddressState, $ErrorAction) {
    if ($IPAddress -eq $localIP) { [pscustomobject]@{PrefixLength=24;SkipAsSource=$false} }
}
function Get-NetUDPEndpoint($LocalPort, $ErrorAction) {
    foreach ($number in $LocalPort) {
        [pscustomobject]@{LocalAddress='0.0.0.0';LocalPort=$number;OwningProcess=11}
    }
}
function Get-Process($Id) {
    if ($Id -ne 11) { throw 'Wrong game.' }
    [pscustomobject]@{Name='plutonium-bootstrapper-win32'; MainWindowTitle=$title; HasExited=$false}
}
function Test-KinoMonitorActive { $fake.active }
function Invoke-KinoMonitor([string[]]$Arguments) {
    $call = $Arguments -join ' '
    $fake.calls += $call
    switch ($Arguments[0]) {
        'filter' {
            switch ($Arguments[1]) {
                'list' { return $fake.filters }
                'add' {
                    if ($fake.filters -ne 'No packet filters.' -or $call -notlike "filter add KinoPair* -t UDP -i $localIP $PeerAddress") {
                        throw 'Unexpected filter.'
                    }
                    $fake.filters = "$($Arguments[2]) UDP $localIP $PeerAddress"
                }
                'remove' {
                    if ($fake.active -or $fake.filters -notmatch '^KinoPair') { throw 'Unsafe cleanup.' }
                    $fake.filters = 'No packet filters.'
                }
                default { throw 'Unexpected filter command.' }
            }
        }
        'start' {
            if ($call -ne 'start --capture --comp nics --counters-only') { throw 'Not counters-only.' }
            if ($fake.failStart) { throw 'Start failed.' }
            $fake.active = $true
        }
        'counters' {
            if ($fake.failRead) { throw 'Counter read failed.' }
            if ($fake.changed) { $fake.filters = 'Somebody else' }
            if ($Arguments[2] -eq 'flow') { 'PrivateAdapter 77   1 75 | 2 662 ' }
        }
        'stop' { $fake.active = $false }
        default { throw 'Unexpected monitor command.' }
    }
}
function Start-Sleep([int]$Milliseconds) { $game.HasExited = $true }
function Reset-CounterMock {
    $script:fake = @{calls=@(); filters='No packet filters.'; active=$false}
    $script:game = [pscustomobject]@{HasExited=$false}
}
function Invoke-PairMock { Start-KinoPairCounters $game $localIP $PeerAddress 5 '' }

$localIP = '10.20.30.11'
$PeerAddress = '10.20.30.12'
Assert-KinoPair $localIP $PeerAddress
foreach ($invalid in $localIP,'10.20.30.0','10.20.30.255','10.20.31.12','127.0.0.1','203.0.113.9','10.20.30.0002') {
    Assert-Failure { Assert-KinoPair $localIP $invalid } 'private'
}
$title = 'Plutonium T5 Co-Op (r1234)'
$null = Get-KinoLocalGame $localIP $PeerAddress 'Connected'
Assert-Failure { Get-KinoLocalGame $localIP $PeerAddress 'LAN' } 'profile'
Assert-Failure { Get-KinoLocalGame $localIP $localIP 'Connected' } 'different machine'
$title += ' (LAN)'
$null = Get-KinoLocalGame $localIP $PeerAddress 'LAN'
foreach ($suffix in '0',' TCP',' other UDP',' 10.20.30.130') {
    if (Test-KinoPairFilter "KinoA UDP $localIP $PeerAddress$suffix" 'KinoA' $localIP $PeerAddress) {
        throw 'Unexpected destination or extra filter accepted.'
    }
}

Reset-CounterMock
$output = Invoke-PairMock | Out-String
if ($output -notmatch 'sample flow 1 75 \| 2 662 drop none' -or
    $output -match 'PrivateAdapter|10\.20\.30\.|77\s+1 75' -or $output -notmatch 'Initial filters restored' -or
    $fake.active -or $fake.filters -ne 'No packet filters.') { throw 'Counter output or cleanup mismatch.' }
foreach ($case in 'filters','active') {
    Reset-CounterMock
    if ($case -eq 'filters') { $fake.filters = 'Prior UDP filter' } else { $fake.active = $true }
    Assert-Failure { Invoke-PairMock } 'Existing'
    if ($fake.calls -ne 'filter list') { throw 'Changed existing monitor state.' }
}
Reset-CounterMock
$fake.failStart = $true
Assert-Failure { Invoke-PairMock } 'Start failed'
if ($fake.calls -contains 'stop' -or $fake.filters -ne 'No packet filters.') { throw 'Failed start cleanup.' }
Reset-CounterMock
$fake.failRead = $true
Assert-Failure { Invoke-PairMock } 'Counter read failed'
if ($fake.active -or $fake.filters -ne 'No packet filters.') { throw 'Failed read cleanup.' }
Reset-CounterMock
$fake.changed = $true
Assert-Failure { Invoke-PairMock } 'Cannot confirm filter ownership'
if ($fake.calls -contains 'filter remove' -or $fake.active) { throw 'Foreign filter removed or own monitor active.' }
'Kino pair counter checks passed (offline).'
