# Kino LAN pregame test / Essai LAN avant la manche

**EN** · This test checks whether a PS5 can find and join an isolated PC lobby. Cross-play remains experimental. Stop before starting a round. Use two ordinary PowerShell windows at the repository root on the same Windows PC.

**FR** · Ce test vérifie si une PS5 peut trouver et rejoindre un salon PC isolé. Le jeu entre plateformes reste expérimental. Arrêtez-vous avant de lancer une manche. Ouvrez deux fenêtres PowerShell sans élévation à la racine du dépôt sur le même PC Windows.

[Bilan r5417 / Findings](RESULTATS.md) · [PC vers PC / PC to PC](lan-crossplay.md#test-pc-vers-pc-sur-le-salon-connecté)

## 1. Offline check / Contrôle hors ligne

```powershell
python -B tools/lan_bridge/session.py --party-demo
```

**EN** · Use Python 3.10 or later. No extra Python packages are needed. Expect `ready_for_game_transport` and `compatibility_established` set to `false`. This checks synthetic messages without opening a network connection.

**FR** · Utilisez Python 3.10 ou plus récent. La bibliothèque standard suffit. Le résultat attendu contient `ready_for_game_transport` et `compatibility_established` à `false`. Ce contrôle utilise des messages fictifs sans connexion réseau.

## 2. PC host / PC hôte

**EN** · Use a working BO1 installation with Plutonium T5 Co-Op **r5369** or **r5417**, the builds accepted by the selector. Close BO1 on the PC. On the PS5, wait at the Zombies menu outside the LAN list. Both devices must share a trusted private IPv4 **/24** network with local broadcasts enabled. BO1 may broadcast its own lobby listing on this network.

**FR** · Utilisez une installation fonctionnelle de BO1 avec Plutonium T5 Co-Op **r5369** ou **r5417**, versions acceptées par le sélecteur. Fermez BO1 sur le PC. Sur PS5, restez au menu Zombies hors de la liste LAN. Les deux appareils doivent partager un réseau IPv4 privé **/24** de confiance qui autorise la diffusion locale. BO1 peut y diffuser sa fiche de salon.

**PowerShell 1**

```powershell
python -B -u tools/lan_bridge/lan_menu/run.py --install --launch --party
```

**EN** · For a custom Steam library, append `--game "<folder containing BlackOps.exe>"`. The launcher installs the generated `t5zr_party` menu and creates a separate local profile. Keep the window open. On the PC main menu press **F9 before opening Zombies**, then **Create Game**. At Kino der Toten press **F6**. Wait for the launcher to confirm the LAN host. If you already opened Zombies, restart this test profile.

**FR** · Pour une autre bibliothèque Steam, ajoutez `--game "<dossier contenant BlackOps.exe>"`. Le lanceur installe le menu généré `t5zr_party` et crée un profil local séparé. Gardez cette fenêtre ouverte. Au menu principal du PC, appuyez sur **F9 avant d’ouvrir Zombies**, puis choisissez **Créer partie**. Sur Kino der Toten, appuyez sur **F6**. Attendez la confirmation de l’hôte LAN dans le lanceur. Si vous avez déjà ouvert Zombies, relancez le profil de test.

**EN** · The commands here do not request administrator privileges. The optional WSL helper in the sources is inactive unless explicitly selected. It can temporarily disable a virtual network adapter. It is not required for this procedure. The menu installer refuses an unrelated existing menu and backs up the recognized older test menu before upgrading it.

**FR** · Ces commandes ne demandent aucun droit administrateur. L’outil WSL facultatif du dépôt reste inactif par défaut. Il peut désactiver temporairement une carte réseau virtuelle. Cette procédure ne l’utilise pas. Le lanceur refuse de remplacer un menu inconnu et sauvegarde l’ancien menu de test reconnu avant sa mise à niveau.

## 3. Verify the lobby / Vérifier le salon

**EN** · In window 2, enter the profile name and temporary label printed on the `Profil LAN` line in window 1, then the PC and PS5 LAN addresses without a prefix. Keep all four values private. Continue only if `--console-check` reports **1/4**. If the three LAN bindings fail verification, check which adapter T5 selected and stop here.

**FR** · Dans la fenêtre 2, saisissez le nom du profil et le nom temporaire indiqués sur la ligne `Profil LAN` de la fenêtre 1, puis les adresses LAN du PC et de la PS5 sans préfixe. Gardez ces quatre valeurs privées. Continuez uniquement si `--console-check` confirme **1/4**. Si les trois ouvertures réseau ne sont pas confirmées, vérifiez la carte choisie par T5 et arrêtez l’essai ici.

**PowerShell 2**

```powershell
$Selector = 'tools/lan_bridge/lan_menu/select_host.py'
$KinoProfile = Read-Host 'kino_lan_party_…'
$KinoLabel = Read-Host 'Kino-…'
$PcLan = Read-Host 'IPv4 PC'
$PsLan = Read-Host 'IPv4 PS5'
python -B $Selector $KinoProfile $PcLan $PsLan --console-check $KinoLabel
```

## 4. One attempt / Une tentative

**PowerShell 2**

```powershell
python -B -u $Selector $KinoProfile $PcLan $PsLan --console-loopback-retries $KinoLabel
```

**EN** · As soon as `En attente d’une recherche LAN` appears, open **Zombies → LAN → Join Game** on PS5. Refresh once after three seconds if needed. If **T5ZR-LAN** appears on Kino at **1/4**, press **X once**. Wait 15 seconds. Decline downloads and mod changes. Leave the PC at the lobby. If the list stays empty, record that separately from a failed join.

**FR** · Dès que `En attente d’une recherche LAN` apparaît, ouvrez **Zombies → LAN → Rejoindre** sur PS5. Si nécessaire, actualisez une fois après trois secondes. Si **T5ZR-LAN** apparaît sur Kino à **1/4**, appuyez **une fois sur X**. Attendez 15 secondes. Refusez tout téléchargement ou changement de mod. Laissez le PC au salon. Distinguez une liste vide d’un échec après sélection.

**EN** · The selector waits at most 120 seconds and answers one matching search from the selected PS5 on UDP 17476. Its reply includes the PC lobby invitation. The relay forwards the initial request and up to five identical retries actually sent by the console before the first reply. It runs for up to 15 seconds, with a limit of 12 forwarded messages each way.

**FR** · Le sélecteur attend au maximum 120 secondes et répond à une seule recherche valide de la PS5 désignée sur UDP 17476. Sa réponse contient l’invitation du salon PC. Le relais transmet la demande initiale et jusqu’à cinq répétitions identiques reçues de la console avant la première réponse. Il fonctionne au plus 15 secondes et transmet au maximum 12 messages par sens.

## 5. Verify and exit / Vérifier et quitter

**EN** · After the command returns, press **F6** on the PC and check the current count in window 2. Only report **2/4** if both devices show the same lobby with both players before the map loads.

**FR** · Une fois la commande terminée, appuyez sur **F6** sur le PC et vérifiez le compteur actuel dans la fenêtre 2. Signalez **2/4** uniquement si les deux appareils affichent le même salon avec les deux joueurs avant le chargement de la carte.

```powershell
python -B $Selector $KinoProfile $PcLan $PsLan --native-count $KinoLabel
```

**EN** · Leave LAN on PS5. On PC, press **Esc** to leave the lobby, **F8** to return to the main menu, then quit BO1. The test menu remains installed. Keep `.lan-bridge-local/`, console logs, addresses, labels, packet contents and session data private. Share only versions, counts and anonymized outcomes.

**FR** · Quittez le LAN sur PS5. Sur PC, appuyez sur **Échap** pour quitter le salon, puis **F8** pour revenir au menu principal et fermez BO1. Le menu de test reste installé. Gardez privés le dossier `.lan-bridge-local/`, les journaux, les adresses, les noms temporaires, le contenu des paquets et les données de session. Partagez seulement les versions, les compteurs et les résultats anonymisés.
