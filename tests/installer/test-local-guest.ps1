#requires -Version 7.0
# Offline checks for the local guest probe. No client or listener is started.
$ErrorActionPreference = 'Stop'
$tool = Join-Path $PSScriptRoot '..\..\tools\Test-T5ZRLocalGuest.ps1'
function Start-Process { throw 'Unexpected launch' }
function Get-NetUDPEndpoint([int]$LocalPort) {
    [pscustomobject]@{ LocalPort=$LocalPort; LocalAddress='127.0.0.1'; OwningProcess=43 }
}
$plan = . $tool
if ($plan.OnlineInvite -or $plan.Type -ne 'connect' -or $plan.HostPort -eq $plan.GuestPort) {
    throw 'Expected a direct connection and distinct ports'
}
$prefix = [byte[]](255,255,255,255)
foreach ($case in @(
    @{Text='connectReq'; Expected='connectReq'}
    @{Text='connectReq '; Expected='other_command'}
    @{Text='ConnectReq'; Expected='other_command'}
    @{Text='connectRes "test"'; Expected='connectRes'}
    @{Text='getinfo xxx'; Expected='getinfo'}
    @{Text='private text'; Expected='other_command'}
)) {
    $packet = [byte[]]($prefix + [Text.Encoding]::ASCII.GetBytes($case.Text))
    if ((Get-T5LocalMessage $packet) -cne $case.Expected) { throw 'Unexpected command classification' }
}
if ((Get-T5LocalMessage ([byte[]](1,2,99))) -ne '0102') { throw 'Expected session envelope' }
if ((Get-T5LocalMessage ([byte[]](11,2,99))) -ne 'other') { throw 'Unknown message was exposed' }
$client = [pscustomobject]@{ Id=43; HasExited=$false }
Assert-T5GuestSocket 28964 $client
foreach ($bad in @([pscustomobject]@{Id=42;HasExited=$false},[pscustomobject]@{Id=43;HasExited=$true})) {
    $refused = $false
    try { Assert-T5GuestSocket 28964 $bad }
    catch { $refused = $_.Exception.Message -like 'Le port UDP*' }
    if (!$refused) { throw 'Wrong or expired port owner accepted' }
}
Write-Host 'Local guest checks passed (offline).'
