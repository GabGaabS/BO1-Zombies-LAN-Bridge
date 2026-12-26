#requires -Version 7.0
# Exercise real WPF events and background jobs with fake game/bridge workers. No window is shown.
$ErrorActionPreference = 'Stop'
if ([Threading.Thread]::CurrentThread.ApartmentState -ne 'STA') { throw 'Run this test with pwsh -STA.' }
$tool = Join-Path $PSScriptRoot '..\..\tools\Show-T5ZRHost.ps1'
. $tool
$copied = @{}
function Set-Clipboard([string]$Value) { $copied.Value = $Value }
$originalLocal = $env:LOCALAPPDATA
$env:LOCALAPPDATA = $PSScriptRoot
$detector = { [pscustomobject]@{ Command = 'connect 192.168.10.3:28960'; Port = 28960; Mod = '' } }
$probe = {
    [CmdletBinding()]
    param([switch]$Check, [switch]$ObserveInvite, [int]$Seconds, [switch]$ConfirmedKinoLobby,
          [string]$PS5, [int]$Players, [switch]$Direct, [switch]$NativeVersion,
          [switch]$RelaySession, [switch]$Headers, [switch]$LocalInterface, [switch]$ExtendedTrial,
          [scriptblock]$OnReady, [scriptblock]$IsCancelled)
    if ($Check) {
        if ($PSBoundParameters.Count -ne 1) { throw 'Unexpected action during refresh.' }
        return 'OK'
    }
    if ($ObserveInvite) {
        if ($Seconds -ne 60 -or $PSBoundParameters.Count -ne 4) { throw 'Unexpected log options.' }
        & $OnReady
        return '{"client_log":{"coverage":"complete_lines","markers":["invite_sent","host_join_request","join_received","SENSITIVE"]}}'
    }
    if (!$ConfirmedKinoLobby -or !($Direct -xor $RelaySession) -or $Headers -ne $RelaySession -or
        ($Direct -and $LocalInterface) -or ($ExtendedTrial -and !$LocalInterface)) {
        throw 'Missing confirmation or unexpected mode.'
    }
    if ($PS5 -eq '192.168.10.4/24') { throw 'SENSITIVE' }
    if ($PS5 -eq '192.168.10.5/24') {
        & $OnReady
        for ($i = 0; $i -lt 200; $i++) {
            if (& $IsCancelled) { return '{"stop":"cancelled"}' }
            Start-Sleep -Milliseconds 25
        }
        throw 'Cancellation timed out.'
    }
    if ($PS5 -ne '192.168.10.2/24') { throw 'Unexpected address.' }
    & $OnReady
    if ($Direct -and !$NativeVersion -and $Players -eq 1) {
        return '{"clients":1,"listings":2,"diagnostic":{"stage":"direct_unobserved"},"client_log":{"coverage":"complete_lines","markers":["party_full","SENSITIVE"]}}'
    }
    if ($Direct -and $NativeVersion -and $Players -eq 2) {
        return '{"clients":2,"listings":0,"diagnostic":{"stage":"no_listing"},"client_log":{"coverage":"no_writes"}}'
    }
    if ($RelaySession -and !$NativeVersion -and !$LocalInterface -and $Players -eq 3) {
        return '{"clients":3,"listings":1,"diagnostic":{"stage":"repeated_pair","pairs":6},"before_session":{"coverage":"complete_lines","markers":["direct_received","SENSITIVE"],"console_response":true},"client_log":{"coverage":"complete_lines","markers":["join_attempt","no_public_slot","member_rejected","session_id_rejected"]},"relay":{"peak_check_ms":17,"late_address_checks":1},"ignored_before_association":2}'
    }
    if ($RelaySession -and !$NativeVersion -and $LocalInterface -and !$ExtendedTrial -and $Players -eq 1) {
        return '{"clients":1,"listings":1,"diagnostic":{"stage":"changed_exchange","first_difference":4},"client_log":{"coverage":"complete_lines","markers":["member_accepted"]}}'
    }
    if ($RelaySession -and !$NativeVersion -and $LocalInterface -and $ExtendedTrial -and $Players -eq 2) {
        return '{"clients":2,"listings":1,"diagnostic":{"stage":"host_replied"},"client_log":{"coverage":"no_writes"}}'
    }
    throw 'Unexpected address, occupancy or route.'
}

function Invoke-PanelClick($name) {
    if (!$ui[$name].IsEnabled) { throw "Button disabled: $name" }
    $ui[$name].RaiseEvent([Windows.RoutedEventArgs]::new([Windows.Controls.Button]::ClickEvent))
}

function Assert-PanelComplete($expected) {
    if (!$state.Job -or !(Wait-Job -Job $state.Job -Timeout 7)) { throw 'Missing or stalled worker.' }
    Update-T5ZRPanelTask
    if ($state.Job -or !$ui.Refresh.IsEnabled -or $timer.IsEnabled -or
        $ui.Status.Text -notmatch $expected -or $ui.Status.Text -match 'SENSITIVE') {
        throw "Unexpected panel result. Expected $expected."
    }
}

try {
    if ($window.IsVisible -or $state.Job -or $ui.ConsoleIP.Text -or $ui.Players.SelectedIndex -ne -1 -or
        $ui.Route.SelectedIndex -ne 3 -or $ui.Launch.IsEnabled) { throw 'Unsafe initial state.' }
    foreach ($dimensions in @([Windows.Size]::new(390,360), [Windows.Size]::new(600,756))) {
        $window.Content.Measure($dimensions)
        $window.Content.Arrange([Windows.Rect]::new($dimensions))
        foreach ($control in 'Launch','Observe','ConsoleIP','Players','Route','Status') {
            if ($ui[$control].ActualWidth -lt 100 -or $ui[$control].ActualHeight -lt 30) {
                throw "Missing or clipped control: $control"
            }
        }
        if ($ui.Status.TranslatePoint([Windows.Point]::new(0,0), $window.Content).Y + $ui.Status.ActualHeight -gt $dimensions.Height) {
            throw 'The ready signal must remain visible.'
        }
    }

    foreach ($selector in $ui.Route, $ui.Players) {
        $grid = [Windows.Media.VisualTreeHelper]::GetChild($selector,0)
        $toggle = [Windows.Media.VisualTreeHelper]::GetChild($grid,0)
        # WPF waits for a loaded window before it can display a popup.
        $toggle.IsChecked = $true
        if (!$selector.ReadLocalValue([Windows.Controls.ComboBox]::IsDropDownOpenProperty) -or
            !$selector.Template.FindName('PART_Popup',$selector)) { throw 'Broken dropdown binding.' }
        $toggle.IsChecked = $false
        if ($selector.ReadLocalValue([Windows.Controls.ComboBox]::IsDropDownOpenProperty)) { throw 'Cannot close dropdown.' }
    }
    Invoke-PanelClick Refresh
    Assert-PanelComplete 'UDP 28960'
    if (!$ui.Copy.IsEnabled -or !$ui.Launch.IsEnabled -or !$ui.Observe.IsEnabled) { throw 'Read failed.' }
    $details = $window.FindName('OtherPC')
    $details.IsExpanded = $true
    Invoke-PanelClick Copy
    if ($copied.Value -ne 'connect 192.168.10.3:28960' -or $ui.Copy.Content -ne 'Copié') {
        throw 'Unexpected LAN command.'
    }
    $details.IsExpanded = $false
    foreach ($bad in '', '8.8.8.8/24', '127.0.0.1/24', '192.168.10.2/23', '192.168.10.2/31',
             '192.168.10.0/24', '10.2.3.15/30', '10.1.2/24', '172.32.0.1/24', '10.1.2.3/24;quit') {
        $ui.ConsoleIP.Text = $bad
        Invoke-PanelClick Launch
        if ($state.Job -or $ui.Status.Text -notmatch 'IPv4') { throw 'Invalid address started the bridge.' }
    }
    $ui.ConsoleIP.Text = '192.168.10.2/24'
    Invoke-PanelClick Launch
    if ($state.Job -or $ui.Status.Text -notmatch 'joueurs') { throw 'Missing occupancy confirmation.' }
    $expected = @('1/4.+jeu gère.+groupe complet','2/4.+Aucune annonce.+Aucune écriture',
                  '3/4.+répètent.+6 fois.+tentative de connexion.+aucune place publique.+membre refusé',
                  '1/4.+Premier écart.+n° 4.+membre accepté.+Vérifie',
                  '2/4.+PC a répondu.+Aucune écriture.+Vérifie')
    foreach ($index in 0..4) {
        $ui.Route.SelectedIndex = $index
        if ($index -eq 4 -and $ui.Limits.Text -notmatch '5 minutes.+premier échange.+15 s de silence.+Fermer.+coupe le relais.+remplacer la sauvegarde') {
            throw 'The extended trial must show its duration, disconnection and save warnings.'
        }
        $ui.Players.SelectedIndex = $index % 3
        Invoke-PanelClick Launch
        if ($ui.Launch.IsEnabled -or $ui.Observe.IsEnabled -or $ui.Route.IsEnabled -or $ui.Refresh.IsEnabled) {
            throw 'Overlapping actions are possible.'
        }
        Assert-PanelComplete $expected[$index]
        if ($index -eq 2 -and $ui.Status.Text -notmatch 'Après la demande PS5.+paquet rejeté.+Avant la demande.+connectReq.+shortversion.+17 ms.+isolé.+ignorés') {
            throw 'The journal control, relay timing or phase attribution was lost.'
        }
    }
    foreach ($case in @(
        @{ Stage='unanswered_request'; Text='aucune réponse au message n° 7' }
        @{ Stage='prefix_only'; Text='23 premiers messages.+seulement compté' }
    )) {
        Show-T5ZRReport @{
            clients=1; listings=1; client_log=@{ coverage='no_writes' }
            diagnostic=@{ stage=$case.Stage; message=7; compared=23 }
        }
        if ($ui.Status.Text -notmatch $case.Text -or $ui.Status.Text -match 'répètent') {
            throw 'An incomplete exchange was misclassified.'
        }
    }
    Show-T5ZRReport @{
        clients=1; listings=1; client_log=@{ coverage='no_writes' }
        before_session=@{ coverage='complete_lines'; mode_check=@{ mode='systemlink_private_host' } }
        diagnostic=@{ stage='host_disconnect' }
    }
    if ($ui.Status.Text -notmatch 'déconnexion dès la première demande.+hôte System Link.+salon privé') {
        throw 'Missing game disconnect or mixed lobby flags.'
    }
    Show-T5ZRReport @{
        clients=1; listings=1; client_log=@{ coverage='no_writes' }
        diagnostic=@{ stage='repeated_pair'; pairs=6 }
        relay=@{ headers=@(
            @{ direction='to_console'; header='0502'; size=15; session_error='bad_security_id' }
            @{ direction='to_pc'; header='0502'; size=15; session_error='bad_security_id' }
            @{ direction='to_console'; header='0502'; size=15; session_error='SENSITIVE' }
        ) }
    }
    if ($ui.Status.Text -notmatch 'identifiant de session invalide \(1 fois\)' -or $ui.Status.Text -match 'SENSITIVE') {
        throw 'Session error reporting must use only known host replies.'
    }
    Invoke-PanelClick Observe
    Assert-PanelComplete "envoi confirmé par le jeu.*demande d’entrée reçue par l’hôte.*demande reçue"
    $guest = Format-T5ZRJournal @{ coverage='complete_lines'
        markers=@('invite_received','address_pending','secure_socket_wait','secure_socket_timeout') }
    if ($guest -notmatch 'invitation reçue.*adresse en attente.*alerte à 5 s.*délai de connexion sécurisée dépassé') {
        throw 'Missing guest connection diagnostics.'
    }
    $lan = Format-T5ZRJournal @{ coverage='complete_lines'
        markers=@('mod_info_requested','mod_info_received','mod_mismatch','already_running') }
    if ($lan -notmatch 'demande reçue sur le mod.*informations reçues sur le mod.*différence de profil.*refus signalé') {
        throw 'Missing LAN connection diagnostics.'
    }
    $menu = Format-T5ZRJournal @{ coverage='complete_lines'
        markers=@('ui_list_opened','ui_refresh_requested','ui_selection_changed',
                  'ui_confirmation_requested','ui_confirm_pressed','PRIVATE') }
    if ($menu -notmatch 'liste LAN ouverte.*actualisation demandée.*changement de sélection.*confirmation demandée.*validation dans le menu' -or
        $menu -match 'PRIVATE|hôte|connexion|membre|entrée signalée') {
        throw 'Menu callbacks must not imply a host or network activity.'
    }
    $selection = Format-T5ZRJournal @{ coverage='complete_lines'
        markers=@('connect_party_called','potential_host_set','PRIVATE') }
    if ($selection -notmatch 'CL_ConnectParty.*hôte potentiel' -or
        $selection -match 'PRIVATE|PartyClient_JoinParty|membre accepté|entrée signalée') {
        throw 'Party selection must not imply a join or reveal unrecognized data.'
    }
    $admission = Format-T5ZRJournal @{ coverage='complete_lines'
        markers=@('join_attempt','join_received','member_accepted','joined_lobby') }
    if ($admission -notmatch "PartyClient_JoinParty.*joinParty.*membre accepté par l’hôte.*entrée signalée par le client") {
        throw 'Missing party join or admission diagnostic.'
    }
    if ($ui.Players.SelectedIndex -ne -1) { throw 'Roster must be confirmed again after an invitation.' }

    $ui.ConsoleIP.Text = '192.168.10.5/24'
    $ui.Players.SelectedIndex = 0
    Invoke-PanelClick Launch
    if ($ui.Status.Text -notmatch 'Attends') { throw 'Signal shown before readiness.' }
    for ($i = 0; $i -lt 100 -and !$state.Flag.Ready; $i++) { Start-Sleep -Milliseconds 25 }
    Update-T5ZRPanelTask
    if ($ui.Status.Text -notmatch 'T5ZR-private.+panneau ouvert' -or
        $ui.Cancel.Visibility -ne 'Visible') { throw 'Missing extended trial signal or cancel control.' }
    Invoke-PanelClick Cancel
    Assert-PanelComplete 'arrêté'

    $ui.ConsoleIP.Text = '192.168.10.4/24'
    Invoke-PanelClick Launch
    Assert-PanelComplete 'interrompu'
    if ($ui.Launch.IsEnabled -or $ui.Copy.IsEnabled -or $ui.Command.Text) { throw 'Stale controls after failure.' }
    $standard = $detector
    $detector = {
        param([switch]$CheckSessionAddress)
        if (!$CheckSessionAddress) { throw 'Missing session address check.' }
        [pscustomobject]@{ Command='connect 192.168.10.3:28960'; Port=28960; Mod=''; SessionAddressMatches=$false }
    }
    Invoke-PanelClick Refresh
    Assert-PanelComplete 'autre adresse.*UDP 3074'
    if (!$ui.Observe.IsEnabled) { throw 'A network warning must not block log observation.' }
    $detector = { [pscustomobject]@{ Command = 'connect 192.168.10.3:28960'; Port = 28960; Mod = 'mods/test' } }
    Invoke-PanelClick Refresh
    Assert-PanelComplete 'indisponibles'
    if ($ui.Launch.IsEnabled -or $ui.Observe.IsEnabled -or !$ui.Copy.IsEnabled -or
        $ui.Profile.Text -notmatch 'Mod chargé') { throw 'Wrong handling of a loaded menu.' }
    $detector = $standard
    $probe = { throw 'SENSITIVE' }
    Invoke-PanelClick Refresh
    Assert-PanelComplete 'indisponibles'
    if ($ui.Launch.IsEnabled -or $ui.Observe.IsEnabled) { throw 'Failed preflight enabled an action.' }
    $detector = { throw 'Plusieurs IPv4 SENSITIVE' }
    Invoke-PanelClick Refresh
    Assert-PanelComplete 'HostAddress'
    $detector = { throw 'SENSITIVE' }
    Invoke-PanelClick Refresh
    Assert-PanelComplete 'non détecté'
    if ($ui.Copy.IsEnabled -or $ui.Command.Text -or $window.IsVisible) { throw 'Unexpected UI state.' }
    Write-Host 'Host panel checks passed (offline).'
} finally {
    $timer.Stop()
    if ($state.Job) {
        Stop-T5ZRPanelTask
        Remove-Job -Job $state.Job -Force
    }
    $window.Close()
    $env:LOCALAPPDATA = $originalLocal
}
