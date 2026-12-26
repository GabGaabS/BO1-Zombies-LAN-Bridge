#requires -Version 7.0
# Windows companion. Only a deliberate PS5 test can publish a LAN listing.
[CmdletBinding()]
param([string]$HostAddress, [switch]$Check)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework
$detector = Join-Path $PSScriptRoot 'Get-T5ZRHost.ps1'
$probe = Join-Path $PSScriptRoot 'Test-T5ZRPrivateKino.ps1'
$options = @{ CheckSessionAddress = $true }
if ($PSBoundParameters.ContainsKey('HostAddress')) { $options.HostAddress = $HostAddress }

[xml]$layout = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
    Title="T5ZR · LAN + Amis" Width="616" Height="862" MinWidth="420" MinHeight="390"
    WindowStartupLocation="CenterScreen" UseLayoutRounding="True"
    Background="#191917" Foreground="#FAF6ED" FontFamily="Segoe UI" FontSize="15"
    TextOptions.TextFormattingMode="Display">
  <Window.Resources>
    <Style TargetType="TextBlock">
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="LineHeight" Value="21"/>
    </Style>
    <Style TargetType="Button">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Padding" Value="14,7"/>
      <Setter Property="MinHeight" Value="36"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#FAF6ED"/>
      <Setter Property="Background" Value="#393834"/>
      <Setter Property="BorderBrush" Value="#918B80"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border Name="Surface" Background="{TemplateBinding Background}" CornerRadius="6"
                    BorderThickness="1" BorderBrush="{TemplateBinding BorderBrush}" Padding="{TemplateBinding Padding}">
              <ContentPresenter VerticalAlignment="Center" HorizontalAlignment="Center" RecognizesAccessKey="True"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="Surface" Property="BorderBrush" Value="White"/></Trigger>
              <Trigger Property="IsPressed" Value="True"><Setter TargetName="Surface" Property="Opacity" Value="0.76"/></Trigger>
              <Trigger Property="IsKeyboardFocused" Value="True">
                <Setter TargetName="Surface" Property="BorderBrush" Value="White"/>
                <Setter TargetName="Surface" Property="BorderThickness" Value="2"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="Surface" Property="Background" Value="#2C2B28"/>
                <Setter TargetName="Surface" Property="BorderBrush" Value="#55524C"/>
                <Setter Property="Foreground" Value="#B5AEA2"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="MinHeight" Value="38"/>
      <Setter Property="Foreground" Value="#FAF6ED"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ComboBox">
            <Grid>
              <ToggleButton Focusable="False" ClickMode="Press" Cursor="Hand"
                     IsChecked="{Binding IsDropDownOpen, RelativeSource={RelativeSource TemplatedParent}, Mode=TwoWay}">
                <ToggleButton.Template>
                  <ControlTemplate TargetType="ToggleButton">
                    <Border Background="Transparent"/>
                  </ControlTemplate>
                </ToggleButton.Template>
              </ToggleButton>
              <Border Name="Field" IsHitTestVisible="False" CornerRadius="5" Background="#282825"
                      BorderBrush="#877F73" BorderThickness="1" Padding="11,6">
                <DockPanel>
                  <Path DockPanel.Dock="Right" Data="M0,0 L5,5 10,0" Stroke="#FAF6ED" StrokeThickness="1.6"
                        VerticalAlignment="Center" Margin="8,0,1,0"/>
                  <ContentPresenter Content="{TemplateBinding SelectionBoxItem}" VerticalAlignment="Center"/>
                </DockPanel>
              </Border>
              <Popup Name="PART_Popup" Placement="Bottom" IsOpen="{TemplateBinding IsDropDownOpen}" Focusable="False">
                <Border Background="#282825" BorderThickness="1" BorderBrush="#877F73"
                        Width="{Binding ActualWidth, RelativeSource={RelativeSource TemplatedParent}}">
                  <ScrollViewer MaxHeight="{TemplateBinding MaxDropDownHeight}" VerticalScrollBarVisibility="Auto">
                    <ItemsPresenter KeyboardNavigation.DirectionalNavigation="Contained"/>
                  </ScrollViewer>
                </Border>
              </Popup>
            </Grid>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="Field" Property="BorderBrush" Value="#FAF6ED"/></Trigger>
              <Trigger Property="IsKeyboardFocusWithin" Value="True"><Setter TargetName="Field" Property="BorderBrush" Value="#FFBB6A"/></Trigger>
              <Trigger Property="IsEnabled" Value="False"><Setter Property="Foreground" Value="#B5AEA2"/></Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="ComboBoxItem">
      <Setter Property="Foreground" Value="#FAF6ED"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ComboBoxItem">
            <Border Name="Item" Padding="11,8" Background="#282825"><ContentPresenter/></Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsSelected" Value="True"><Setter Property="Foreground" Value="#FFBB6A"/></Trigger>
              <Trigger Property="IsHighlighted" Value="True">
                <Setter TargetName="Item" Property="Background" Value="#FFBB6A"/>
                <Setter Property="Foreground" Value="#191917"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="FontFamily" Value="Consolas"/>
      <Setter Property="FontSize" Value="16"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#282825"/>
      <Setter Property="Padding" Value="10,6"/>
      <Setter Property="BorderBrush" Value="#877F73"/>
      <Setter Property="CaretBrush" Value="White"/>
      <Style.Triggers>
        <Trigger Property="IsKeyboardFocused" Value="True"><Setter Property="BorderBrush" Value="#FFBB6A"/></Trigger>
      </Style.Triggers>
    </Style>
  </Window.Resources>
  <DockPanel>
    <DockPanel DockPanel.Dock="Top" Margin="26,19,26,12">
      <Button Name="Refresh" DockPanel.Dock="Right" Content="Actualiser" VerticalAlignment="Center"
              AutomationProperties.HelpText="Vérifier le client, le réseau et le profil du PC"/>
      <StackPanel>
        <TextBlock Foreground="#FFBB6A" FontWeight="SemiBold" FontSize="13">BO1 ZOMBIES  ·  LAN + AMIS</TextBlock>
        <TextBlock FontSize="32" FontFamily="Bahnschrift SemiCondensed, Segoe UI" FontWeight="SemiBold" LineHeight="40">Kino der Toten</TextBlock>
      </StackPanel>
    </DockPanel>
    <Border DockPanel.Dock="Bottom" Background="#302E29" Padding="26,12">
      <DockPanel>
        <Button Name="Cancel" DockPanel.Dock="Right" Content="Arrêter" Margin="10,0,0,0"
                VerticalAlignment="Center" Visibility="Collapsed"/>
        <ScrollViewer MaxHeight="150" VerticalScrollBarVisibility="Auto" HorizontalScrollBarVisibility="Disabled">
          <TextBlock Name="Status" VerticalAlignment="Center" FontSize="14" MinHeight="42"
                     AutomationProperties.LiveSetting="Polite"/>
        </ScrollViewer>
      </DockPanel>
    </Border>
    <ScrollViewer VerticalScrollBarVisibility="Auto" HorizontalScrollBarVisibility="Disabled">
      <StackPanel Margin="26,0,26,18">
        <TextBlock Foreground="#DDD7CC">PC · Zombies → En ligne → Partie privée. Reste au salon sur Kino.</TextBlock>
        <Border BorderBrush="#514E47" BorderThickness="0,1,0,0" Margin="0,16,0,0" Padding="0,13,0,0">
          <StackPanel>
            <TextBlock FontFamily="Bahnschrift SemiCondensed, Segoe UI" FontWeight="SemiBold" FontSize="21" LineHeight="26">Joueurs PC</TextBlock>
            <TextBlock Foreground="#D1CCC1" Margin="0,3,0,10" FontSize="14">Pour suivre une invitation, lance la lecture puis invite ton ami via Amis.</TextBlock>
            <Button Name="Observe" HorizontalAlignment="Left" Content="Lire le journal pendant 60 s" IsEnabled="False"/>
          </StackPanel>
        </Border>
        <TextBlock Margin="0,18,0,0" FontFamily="Bahnschrift SemiCondensed, Segoe UI" FontSize="21" FontWeight="SemiBold" LineHeight="26">Connexion PS5</TextBlock>
        <TextBlock Foreground="#D1CCC1" FontSize="14" Margin="0,3,0,11">Compte-toi dans le salon. Reste hors de la liste LAN jusqu’au signal.</TextBlock>
        <Grid>
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="*"/>
            <ColumnDefinition Width="12"/>
            <ColumnDefinition Width="128"/>
          </Grid.ColumnDefinitions>
          <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="38"/>
          </Grid.RowDefinitions>
          <TextBlock Margin="0,0,0,5">IPv4 de la PS5 et préfixe</TextBlock>
          <TextBlock Grid.Column="2" Margin="0,0,0,5">Joueurs présents</TextBlock>
          <TextBox Name="ConsoleIP" Grid.Row="1" AutomationProperties.Name="IPv4 et préfixe de la PS5" SpellCheck.IsEnabled="False"/>
          <ComboBox Name="Players" Grid.Row="1" Grid.Column="2" VerticalContentAlignment="Center"
                    AutomationProperties.Name="Nombre de joueurs déjà présents dans le salon">
            <ComboBoxItem>1 / 4</ComboBoxItem>
            <ComboBoxItem>2 / 4</ComboBoxItem>
            <ComboBoxItem>3 / 4</ComboBoxItem>
          </ComboBox>
        </Grid>
        <TextBlock Foreground="#C5BFB4" FontSize="13" Margin="0,3,0,11">Exemple 192.168.10.2/24 pour le masque 255.255.255.0. Préfixes /24 à /30.</TextBlock>
        <TextBlock Margin="0,0,0,5">Type d’essai</TextBlock>
        <ComboBox Name="Route" SelectedIndex="3" AutomationProperties.Name="Type d’essai PS5">
          <ComboBoxItem>Direct · Annonce console 3145</ComboBoxItem>
          <ComboBoxItem>Direct · Annonce PC 3141</ComboBoxItem>
          <ComboBoxItem>Diagnostic · Relais via 127.0.0.1</ComboBoxItem>
          <ComboBoxItem>Diagnostic · Relais via l’IPv4 du PC</ComboBoxItem>
          <ComboBoxItem>Relais prolongé · IPv4 du PC, 5 min</ComboBoxItem>
        </ComboBox>
        <TextBlock Name="Limits" Foreground="#D1CCC1" Margin="0,7,0,3" FontSize="14"/>
        <TextBlock Foreground="#D1CCC1" FontSize="14">Jusqu’à 3 annonces sur le LAN avec l’IPv4 du PC. Accès PS5 encore en test.</TextBlock>
        <Button Name="Launch" Margin="0,13,0,0" Background="#FFBB6A" BorderBrush="#FFBB6A" Foreground="#191917"
                MinHeight="44" Content="Confirmer le salon et lancer l’essai" IsEnabled="False"/>
        <Expander Name="OtherPC" Header="Commande LAN pour un autre PC" Foreground="#FAF6ED" Margin="0,16,0,0">
          <StackPanel>
            <TextBlock Foreground="#D1CCC1" Margin="0,7,0,9" FontSize="14">À essayer dans la console T5 du second PC. La commande ne garantit pas l’accès au salon privé.</TextBlock>
            <DockPanel>
              <Button Name="Copy" DockPanel.Dock="Right" Content="Copier" Width="92" IsEnabled="False"/>
              <TextBox Name="Command" IsReadOnly="True" AutomationProperties.Name="Commande LAN du PC invité"/>
            </DockPanel>
          </StackPanel>
        </Expander>
        <Border BorderBrush="#514E47" BorderThickness="0,1,0,0" Padding="0,12,0,0" Margin="0,16,0,0">
          <StackPanel>
            <TextBlock Name="Profile" FontWeight="SemiBold" FontSize="14"/>
            <TextBlock Name="Save" Foreground="#D1CCC1" FontSize="14" Margin="0,3,0,0"/>
          </StackPanel>
        </Border>
      </StackPanel>
    </ScrollViewer>
  </DockPanel>
</Window>
'@
$window = [Windows.Markup.XamlReader]::Load([Xml.XmlNodeReader]::new($layout))
$window.MaxHeight = [Math]::Max($window.MinHeight, [Windows.SystemParameters]::WorkArea.Height - 24)
$window.MaxWidth = [Math]::Max($window.MinWidth, [Windows.SystemParameters]::WorkArea.Width - 24)
$ui = @{}
foreach ($name in 'Refresh','Cancel','Status','ConsoleIP','Players','Route','Limits','Launch',
                 'Observe','Copy','Command','Profile','Save') {
    $ui[$name] = $window.FindName($name)
}

function Show-T5ZRProfile($data) {
    $ui.Command.Text = $data.Command
    $ui.Copy.IsEnabled = $true
    if ($data.Mod) {
        $ui.Profile.Text = "Mod chargé · $($data.Mod)"
        $ui.Save.Text = 'Le jeu peut demander un téléchargement aux invités. Décharge le mod via le menu Mods puis actualise.'
        return
    }

    $ui.Profile.Text = 'Profil standard · Aucun mod de menu chargé'
    $ui.Save.Text = 'Aucune sauvegarde v8 confirmée sur disque.'
    $config = Join-Path $env:LOCALAPPDATA 'Plutonium\storage\t5\players\config.cfg'
    $save = @{}
    foreach ($line in (Get-Content -LiteralPath $config -ErrorAction SilentlyContinue)) {
        if ($line -match '^seta?\s+zr_sv_(format|valid|map|round|player_count)\s+"([a-z0-9_]+)"\s*$') {
            $save[$Matches[1]] = $Matches[2]
        }
    }
    if ($save.valid -eq '1' -and $save.format -eq '8' -and $save.round -match '^[1-9][0-9]*$' -and
        $save.player_count -match '^[1-4]$' -and $save.map) {
        $map = if ($save.map -eq 'zombie_theater') { 'Kino der Toten' } else { $save.map }
        $ui.Save.Text = "$map · Manche $($save.round) · $($save.player_count)/4 places enregistrées sur disque. Une nouvelle partie peut remplacer cette sauvegarde."
    }
}

function Set-T5ZRPanelStatus([string]$Message, [switch]$Warning) {
    $ui.Status.Foreground = if ($Warning) { '#FFCA89' } else { '#FAF6ED' }
    $ui.Status.Text = $Message
}

function Show-T5ZRLimits {
    $ui.Limits.Text = switch ($ui.Route.SelectedIndex) {
        0 { 'Le jeu gère la connexion. Ouvre la liste LAN dans les 45 s après le signal. Tu as ensuite 40 s pour choisir le salon.' }
        1 { 'Essai de visibilité avec la version PC. Ouvre la liste LAN dans les 45 s après le signal et observe pendant 40 s, sans rejoindre.' }
        4 { "Au signal, ouvre la liste LAN sous 90 s puis choisis le salon sous 40 s. Le relais dure au plus 5 minutes dès le premier échange et s’arrête après 15 s de silence dans un sens. Fermer le panneau coupe le relais. Lancer la partie peut remplacer la sauvegarde." }
        default { "Au signal, ouvre la liste LAN sous 90 s puis choisis le salon sous 40 s. Le relais s’arrête après 15 s ou 12 messages par sens. Reste au salon." }
    }
}

function Test-T5ZRPanelAddress([string]$Cidr) {
    if ($Cidr -notmatch '^((?:10|192\.168|172\.(?:1[6-9]|2[0-9]|3[01]))(?:\.[0-9]{1,3}){2,3})/(2[4-9]|30)\z') { return $false }
    $ip = $null
    if (![ipaddress]::TryParse($Matches[1], [ref]$ip) -or $ip.ToString() -cne $Matches[1]) { return $false }
    $hostMask = (1 -shl (32 - [int]$Matches[2])) - 1
    $last = $ip.GetAddressBytes()[3] -band $hostMask
    return $last -ne 0 -and $last -ne $hostMask
}

function Format-T5ZRJournal($log) {
    # Only these fixed labels may reach the UI, never an unknown marker or a log line.
    $labels = @{
        host_start='démarrage du groupe'
        session_create_requested='création de session demandée'
        session_create_zero='création, code 0'
        session_create_nonzero='création, code non nul'
        session_status_unavailable='statut de création indisponible'
        qos_listen_requested='écoute QoS demandée'
        session_modified='mise à jour de session terminée'
        getinfo_not_host='demande de fiche ignorée car le jeu ne se considère pas hôte'
        join_received='demande reçue par le groupe (joinParty)'; join_refused='refus'; inactive_party='salon inactif'
        direct_received='demande directe (connectReq)'; direct_reply='réponse directe (connectRes)'
        mod_info_requested='demande reçue sur le mod'; mod_info_received='informations reçues sur le mod'
        mod_mismatch='différence de profil de mod signalée par le jeu'
        session_id_unregistered='identifiant de sécurité non enregistré'
        session_id_rejected='paquet rejeté pour identifiant invalide (QoS)'
        session_reset_received='réinitialisation reçue pour identifiant invalide'
        session_id_missing='identifiant de session introuvable'
        session_established='échange DTLS établi'
        wrong_netcode='version réseau différente'; session_error='erreur de session'
        already_running='refus signalé « partie en cours »'; ranked_or_full='partie classée ou complète'
        no_public_slot='aucune place publique'; party_full='groupe complet'
        member_rejected='membre refusé'; member_accepted="membre accepté par l’hôte"
        joined_lobby='entrée signalée par le client'; invite_accepted='invitation acceptée'
        invite_sent='envoi confirmé par le jeu'; invite_received='invitation reçue'
        host_join_request="demande d’entrée reçue par l’hôte"
        address_pending='adresse en attente de résolution'
        secure_socket_wait='connexion sécurisée en attente (alerte à 5 s)'
        secure_socket_timeout='délai de connexion sécurisée dépassé'
        session_lookup='session trouvée'; address_error="erreur d’adresse"
        ui_list_opened='liste LAN ouverte'
        ui_refresh_requested='actualisation demandée'
        ui_selection_changed='changement de sélection signalé'
        ui_confirmation_requested='confirmation demandée'
        ui_confirm_pressed='validation dans le menu'
        connect_party_called='appel de CL_ConnectParty'
        potential_host_set='hôte potentiel sélectionné'
        join_attempt='tentative de connexion au groupe (PartyClient_JoinParty)'
        server_redirect='redirection vers le serveur'
    }
    switch ($log.coverage) {
        'no_writes' { 'Aucune écriture dans le journal.' }
        'complete_lines' {
            $clues = foreach ($key in $log.markers) {
                if ($key -is [string] -and $labels.ContainsKey($key)) { $labels[$key] }
            }
            if ($clues) { "Indices dans le journal · $($clues -join ', ')." }
            else { 'Aucun indice reconnu dans les nouvelles lignes.' }
        }
        default { 'Lecture du journal incomplète.' }
    }
}

function Show-T5ZRReport($report) {
    if ($report.stop -eq 'cancelled' -or $state.Flag.Cancelled) {
        Set-T5ZRPanelStatus 'Essai arrêté.'
        return
    }
    $journal = Format-T5ZRJournal $report.client_log
    if ($report.before_session) {
        $journal = "Après la demande PS5 · $journal"
        if ($report.before_session.markers) {
            $journal += " Avant la demande · $(Format-T5ZRJournal $report.before_session)"
        }
    }
    if ($report.before_session.console_response) {
        $journal += ' Réponse à shortversion relevée avant la demande.'
    } elseif ($report.client_log.console_response) {
        $journal += ' Réponse à shortversion relevée.'
    }
    $readback = $report.client_log.mode_check
    if (!$readback) { $readback = $report.before_session.mode_check }
    if ($readback) {
        $journal += switch ($readback.mode) {
            'private_host' { ' Le jeu indique un salon privé.' }
            'systemlink_private_host' { ' Le jeu indique un hôte System Link en salon privé avec onlinegame à 1.' }
            'systemlink_online_host' { ' Le jeu indique un hôte System Link hors salon privé avec onlinegame à 1.' }
            'systemlink_selected' { " System Link sélectionné, rôle d’hôte à confirmer." }
            'systemlink_host' { ' Le jeu indique un hôte System Link avec onlinegame à 0.' }
            default { ' Mode du salon indéterminé.' }
        }
    }
    if ($state.Mode -eq 'Observe') {
        Set-T5ZRPanelStatus "$journal Vérifie le compteur du salon sur les deux PC."
        return
    }
    if ($report.listings -notin 0,1,2,3 -or $report.clients -notin 1,2,3) { throw 'Bilan incomplet.' }
    $summary = switch ($report.diagnostic.stage) {
        'no_listing'        { 'Aucune annonce envoyée. Vérifie le réseau et ouvre la liste après le signal.' }
        'direct_unobserved' { 'Le jeu gère la suite. Vérifie la liste sur PS5.' }
        'listed'            { 'Aucune tentative reçue par le relais. Vérifie la liste sur PS5.' }
        'address_request'   { "La PS5 a demandé une vérification d’adresse." }
        'address_confirmed' { "Le relais a répondu à la demande d’adresse." }
        'session_request'   { 'Demande de session reçue. Aucune réponse du PC observée.' }
        'host_replied'      { 'Le PC a répondu.' }
        'host_disconnect'   { 'Le PC a répondu par une déconnexion dès la première demande. Le relais a arrêté le test.' }
        'repeated_pair'     { "Après la première réponse, les deux jeux répètent le même échange ($([int]$report.diagnostic.pairs) fois)." }
        'unanswered_request' { "Le PC a répondu au début. Le relais n’a vu aucune réponse au message n° $([int]$report.diagnostic.message) avant son arrêt." }
        'prefix_only'       { "Les $([int]$report.diagnostic.compared) premiers messages suivent la séquence de référence. Le relais a seulement compté les suivants." }
        'changed_exchange'  { "Premier écart avec le test de référence au message n° $([int]$report.diagnostic.first_difference)." }
        default             { 'Vérifie la liste sur PS5.' }
    }
    $rejections = @($report.relay.headers | Where-Object {
        $_.direction -eq 'to_console' -and $_.header -eq '0502' -and $_.size -eq 15 -and
        $_.session_error -eq 'bad_security_id'
    }).Count
    if ($rejections) {
        $summary = "Le PC a signalé un identifiant de session invalide ($rejections fois). $summary"
    }
    $stop = switch ($report.relay.stop) {
        'rate_limit' { 'Débit maximal atteint.' }
        'out_of_band' { 'Message hors session écarté.' }
        'size_limit' { 'Taille de message hors limites.' }
        'duration' { 'Délai du relais écoulé.' }
        'expired' { 'Délai de sélection écoulé.' }
        'limit' { 'Limite de messages atteinte.' }
    }
    $timing = if ($null -ne $report.relay.peak_check_ms) {
        "Contrôle Windows le plus long du relais · $([int]$report.relay.peak_check_ms) ms."
    }
    if ($report.relay.late_address_checks) { $timing += " Nouveau contrôle d’adresse isolé." }
    if ($report.ignored_before_association) { $timing += ' Messages hors séquence ignorés.' }
    Set-T5ZRPanelStatus "Annonces envoyées · $([int]$report.listings) sur 3. Salon déclaré à $([int]$report.clients)/4. $summary $stop $journal Vérifie le compteur dans le jeu. $timing"
}

# Only the dispatcher touches WPF controls. Workers signal readiness after binding their sockets.
$timer = [Windows.Threading.DispatcherTimer]::new()
$timer.Interval = [TimeSpan]::FromMilliseconds(150)
$state = @{ Job = $null; Flag = $null; Available = $false; Mode = ''; Notified = $false }

function Update-T5ZRButtons {
    $free = !$state.Job
    $ui.Refresh.IsEnabled = $free
    foreach ($control in $ui.Route, $ui.ConsoleIP, $ui.Players) { $control.IsEnabled = $free }
    $ui.Observe.IsEnabled = $free -and $state.Available
    $ui.Launch.IsEnabled = $ui.Observe.IsEnabled
    $ui.Cancel.Visibility = if ($free -or $state.Mode -eq 'Read') { 'Collapsed' } else { 'Visible' }
    $ui.Cancel.IsEnabled = $true
}

function Start-T5ZRPanelTask([ValidateSet('Read','Observe','Launch')]$Action) {
    if ($state.Job) { return }
    $state.Mode = $Action
    $state.Notified = $false
    $state.Flag = [hashtable]::Synchronized(@{ Ready = $false; Cancelled = $false })
    try {
        if ($Action -eq 'Read') {
            $state.Available = $false
            $ui.Copy.IsEnabled = $false
            $ui.Copy.Content = 'Copier'
            $ui.Command.Clear()
            $ui.Profile.Text = 'Profil à vérifier'
            $ui.Save.Text = 'Actualise après tout changement de profil.'
            Set-T5ZRPanelStatus 'Vérification du client T5 et des ports du PC…'
            $state.Job = Start-ThreadJob -ArgumentList $detector,$options,$probe -ScriptBlock {
                param($detect, $params, $test)
                $ErrorActionPreference = 'Stop'
                $data = & $detect @params
                $ok = $false
                if (!$data.Mod) {
                    try { $null = & $test -Check; $ok = $true } catch { $ok = $false }
                }
                [pscustomobject]@{ HostData = $data; Available = $ok }
            }
        } else {
            if (!$state.Available) { return }
            if ($Action -eq 'Observe') {
                $settings = @{ ObserveInvite = $true; Seconds = 60 }
            } else {
                $ip = $ui.ConsoleIP.Text.Trim()
                if (!(Test-T5ZRPanelAddress $ip)) {
                    Set-T5ZRPanelStatus 'Saisis une IPv4 privée de la console avec son préfixe de /24 à /30.' -Warning
                    return
                }
                $count = $ui.Players.SelectedIndex + 1
                if ($count -notin 1,2,3) {
                    Set-T5ZRPanelStatus 'Sélectionne le nombre de joueurs déjà présents sur Kino, hôte compris.' -Warning
                    return
                }
                $settings = @{ ConfirmedKinoLobby = $true; PS5 = $ip; Players = $count }
                switch ($ui.Route.SelectedIndex) {
                    0 { $state.Mode = 'Direct'; $settings.Direct = $true }
                    1 { $state.Mode = 'Native'; $settings.Direct = $true; $settings.NativeVersion = $true }
                    { $_ -in 2,3,4 } {
                        $state.Mode = 'Relay'
                        $settings.RelaySession = $true
                        $settings.Headers = $true
                        if ($_ -in 3,4) { $settings.LocalInterface = $true }
                        if ($_ -eq 4) {
                            $settings.ExtendedTrial = $true
                            $state.Mode = 'Extended'
                        }
                    }
                    default { return }
                }
            }
            Set-T5ZRPanelStatus 'Préparation en cours. Attends le signal avant de continuer.'
            $state.Job = Start-ThreadJob -ArgumentList $probe,$settings,$state.Flag -ScriptBlock {
                param($test, $params, $panelFlag)
                $ErrorActionPreference = 'Stop'
                & $test @params -OnReady { $panelFlag.Ready = $true } -IsCancelled { $panelFlag.Cancelled }
            }
        }
        Update-T5ZRButtons
        $timer.Start()
    } catch {
        Set-T5ZRPanelStatus 'Démarrage impossible. Vérifie PowerShell 7 et actualise.' -Warning
    }
}

function Update-T5ZRPanelTask {
    if (!$state.Job) { return }
    if ($state.Job.State -in 'NotStarted','Running') {
        if ($state.Flag.Ready -and !$state.Flag.Cancelled -and !$state.Notified) {
            $state.Notified = $true
            $signal = switch ($state.Mode) {
                'Observe' { 'Lecture active. Invite maintenant ton ami via Amis et vérifie le compteur pendant 60 s.' }
                'Direct'  { 'Prêt. Sur la PS5, ouvre la liste LAN et sélectionne T5ZR-direct. Vérifie le compteur du salon PC.' }
                'Native'  { 'Prêt. Sur la PS5, ouvre la liste LAN et cherche T5ZR-direct sans le rejoindre.' }
                'Relay'   { 'Prêt. Sur le PC, tu peux saisir shortversion dans la console ² pour tester le journal. Puis ouvre la liste LAN sur PS5 et sélectionne T5ZR-private une fois.' }
                'Extended' { 'Prêt. Sur la PS5, sélectionne T5ZR-private. Garde ce panneau ouvert et vérifie le groupe sur les deux écrans avant de tester le chargement.' }
            }
            Set-T5ZRPanelStatus $signal
        }
        return
    }
    $timer.Stop()
    try {
        $result = Receive-Job -Job $state.Job -ErrorAction Stop
        if ($state.Mode -eq 'Read') {
            if (!$result.HostData.Command) { throw 'Adresse indisponible.' }
            Show-T5ZRProfile $result.HostData
            $state.Available = $result.Available
            if ($state.Available -and $result.HostData.SessionAddressMatches -eq $false) {
                Set-T5ZRPanelStatus "T5 a choisi une autre adresse pour les invitations (UDP 3074). Vérifie les cartes réseau du PC avant d’inviter." -Warning
            } elseif ($state.Available) {
                Set-T5ZRPanelStatus "Client T5 vérifié · UDP $($result.HostData.Port). Vérifie le salon et le compteur avant chaque essai."
            } else {
                Set-T5ZRPanelStatus 'Essais indisponibles. Ouvre BO1 en ligne sans mod de menu puis actualise.' -Warning
            }
        } else {
            if (!$result -or $result -isnot [string]) { throw 'Bilan indisponible.' }
            Show-T5ZRReport ($result | ConvertFrom-Json -ErrorAction Stop)
            if ($state.Mode -eq 'Observe') { $ui.Players.SelectedIndex = -1 }
        }
    } catch {
        $state.Available = $false
        $ui.Copy.IsEnabled = $false
        $ui.Command.Clear()
        if ($state.Mode -eq 'Read') {
            if ($_.Exception.Message -like 'Plusieurs IPv4*') {
                Set-T5ZRPanelStatus "Plusieurs réseaux actifs. Relance Show-T5ZRHost.ps1 avec -HostAddress et l’adresse du PC sur le réseau de jeu." -Warning
            } else {
                Set-T5ZRPanelStatus 'Hôte non détecté. Vérifie que seul T5 Zombies est ouvert et que le réseau local est actif, puis actualise.' -Warning
            }
        } else {
            Set-T5ZRPanelStatus 'Essai interrompu. Vérifie le jeu, le réseau local et Python 3.10 ou plus récent, puis actualise.' -Warning
        }
    } finally {
        Remove-Job -Job $state.Job
        $state.Job = $null
        Update-T5ZRButtons
    }
}

function Stop-T5ZRPanelTask {
    if (!$state.Job) { return }
    $state.Flag.Cancelled = $true
    $ui.Cancel.IsEnabled = $false
    Set-T5ZRPanelStatus 'Arrêt en cours…'
}

$timer.Add_Tick({ Update-T5ZRPanelTask })
$ui.Route.Add_SelectionChanged({ Show-T5ZRLimits })
$ui.Refresh.Add_Click({ Start-T5ZRPanelTask Read })
$ui.Launch.Add_Click({ Start-T5ZRPanelTask Launch })
$ui.Observe.Add_Click({ Start-T5ZRPanelTask Observe })
$ui.Cancel.Add_Click({ Stop-T5ZRPanelTask })
$ui.Copy.Add_Click({
    try {
        Set-Clipboard -Value $ui.Command.Text
        $ui.Copy.Content = 'Copié'
    } catch { Set-T5ZRPanelStatus 'Sélectionne la commande et utilise Ctrl+C.' -Warning }
})
Show-T5ZRLimits

# Dot-sourcing constructs the panel only, so the offline test can substitute both workers.
if ($MyInvocation.InvocationName -eq '.') { return }
try {
    if ($Check) {
        Start-T5ZRPanelTask Read
        if (!$state.Job -or !(Wait-Job -Job $state.Job -Timeout 30)) { throw 'Délai de détection dépassé.' }
        Update-T5ZRPanelTask
        # A window without a native handle has no desired size. Lay out its content directly.
        $size = [Windows.Size]::new($window.Width, $window.Height)
        $window.Content.Measure($size)
        $window.Content.Arrange([Windows.Rect]::new($size))
        if (!$ui.Copy.IsEnabled -or !$ui.Command.Text -or !$ui.Profile.Text -or
            !$ui.Launch.ActualWidth -or !$ui.Status.ActualHeight) { throw 'Hôte indisponible.' }
        $ui.Command.Text
        $ui.Status.Text
        $ui.Profile.Text
        $ui.Save.Text
        $window.Close()
        return
    }
    $window.Add_Loaded({ Start-T5ZRPanelTask Read })
    [void]$window.ShowDialog()
} finally {
    $timer.Stop()
    if ($state.Job) {
        Stop-T5ZRPanelTask
        if ($state.Mode -ne 'Read') { $null = Wait-Job -Job $state.Job -Timeout 3 }
        Remove-Job -Job $state.Job -Force
    }
}
