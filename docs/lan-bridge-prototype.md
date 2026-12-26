# Prototype LAN BO1 Zombies PS5 / Plutonium

> Archive du prototype initial. Consulter le [bilan de la campagne](RESULTATS.md) et le [protocole actuel](REPRODUCE.md) avant tout essai. Les fichiers de mesure bruts restent privés.

Pour la version **PS5 native**, commencer par le [parcours guidé de découverte et de relais](lan-crossplay.md).
Cette page détaille les outils individuels et le mode manuel.

**Le salon Kino est visible sur la PS5. La connexion à la session reste en échec.**

Pour isoler l’effet de la traduction, lancer le [test PC vers PC sur le salon connecté](lan-crossplay.md#test-pc-vers-pc-sur-le-salon-connecté) avec `Kino-PC.cmd`. Pour décoder une recherche publique et une réponse fictive hors ligne, utiliser `python -B -m tools.lan_bridge.party_codec --demo`.

Pour contrôler [la traduction du salon avant la manche](lan-crossplay.md#passerelle-du-salon-lan-avant-la-manche) sans jeu ni réseau, exécuter `python -B tools/lan_bridge/session.py --party-demo`. La simulation s’arrête à la première demande de session.

Le prototype capture les datagrammes UDP IPv4 de machines choisies, compare les
traces et peut relayer les octets entre une PS5 et un hôte Plutonium précis.
Le relais général conserve les messages. Le diagnostic Kino sur le PC peut
traduire une demande et les champs publics de la réponse. Un mode expérimental
permet de relayer une tentative directe au format T5. La négociation d'une
session PlayStation reste à résoudre.

Les scripts restent séparés de T5ZR : aucune installation GSC, modification de
sauvegarde, DLL, injection ou modification mémoire. Le DNS n'intervient pas dans
cette première expérience LAN. Aucun port n'est présumé compatible.

## Contenu et besoins

| Outil | Fonction |
|---|---|
| `tools/lan_bridge/check.py` | Diagnostic local : Python, ressources, interfaces, droits de capture et disponibilité facultative d'un port UDP loopback. |
| `tools/lan_bridge/capture.py` | Capture passive sur une interface Linux ; filtre sur une ou plusieurs IP, durée et volume bornés. |
| `tools/lan_bridge/analyze.py` | Analyse et comparaison hors ligne des traces JSONL, également sous Windows. |
| `tools/lan_bridge/discovery.py` | Lecture des fiches de découverte T5 et PS5, traduction de la recherche observée et contrôle des champs publics. |
| `tools/lan_bridge/party_codec.py` | Conversion de la recherche de groupe et de la fiche du salon Kino entre le PC et la PS5. |
| `tools/lan_bridge/party_link.py` | Vérification de l’adresse du relais, suivi des étapes et classement du premier retour du PC. |
| `tools/lan_bridge/session.py` | [Simulation et comparaison hors ligne de Kino](lan-crossplay.md#comparer-3141-et-3145-hors-ligne) dans les deux sens. Le rapport indique quels champs de session sont présents ou vides. |
| `tools/lan_bridge/compare_broadcasts.py` | Comparaison hors ligne de deux fenêtres de diffusion PS5 et PC, avec filtre par port source PC et compteurs de découverte. |
| `tools/lan_bridge/compat.py` | Sélection du port de découverte sur capture, comparaison hors ligne et rapport sans adresses. |
| `tools/lan_bridge/framed.py` | Deux recherches et trois témoins pour les messages de 20 octets sur UDP 17476. En option, mesure de la réponse du PC à une nouvelle requête. |
| `tools/lan_bridge/kino.py` | Comparaison avec la fiche Kino PS5. Le lanceur Windows `tools/Start-T5ZRLocalKino.ps1` démarre le serveur de test. |
| `tools/lan_bridge/campaign.py` | [Campagne guidée sur le PC hôte](lan-crossplay.md#campagne-guidée-sur-le-pc-hôte). Contrôles T5, témoin silencieux, cinq annonces et bilan sans contenu de session. |
| `tools/lan_bridge/native_route.py` | Sur Linux, identifie la destination de la réponse native et vérifie sa somme de contrôle. |
| `tools/lan_bridge/route_preview.py` | Découverte validée à 0/4 et 1/4, contrôle d'adresse et essai borné vers le port de session du serveur dédié. |
| `tools/lan_bridge/lobby.py` | [Trajet expérimental vers Kino](lan-crossplay.md#tester-le-trajet-vers-le-serveur-kino) sur le PC hôte. Contrôle en boucle locale ou écoute LAN de 120 secondes au maximum. |
| `tools/lan_bridge/relay.py` | Relais UDP vers une cible fixe. Une IP cliente, un port source par défaut et quatre au maximum. |
| `tools/lan_bridge/package.py` | Archive ZIP autonome avec les seuls outils, tests et documentation. |

- Python **3.10 ou plus récent**, bibliothèque standard uniquement ; Debian 12
  convient. Pas de Docker, serveur web, base de données ou installation pip.
- PS5, PC et serveur sur le même réseau local, sans isolation des clients Wi-Fi
  ni réseau invité. Une liaison Ethernet facilite l'observation des broadcasts.
- La capture Linux nécessite `sudo` pour cette commande ou des droits raw socket
  déjà disponibles. Le relais sur un port supérieur à 1023 s'exécute sans root.
- Une interface connectée au LAN et quelques dizaines de Mo disponibles pour
  les traces. L'analyse peut se faire sur le PC pour ménager le serveur.

La capture s'arrête après 120 secondes, 20 000 datagrammes correspondants,
200 000 trames examinées ou 32 MiB de journal, suivant la première limite
atteinte. Le relais s'arrête après 120 secondes, 2 000 datagrammes ou 8 MiB de
données utiles et limite le débit à 200 datagrammes/s. Il s'agit de limites de
diagnostic, pas d'un réglage prévu pour une partie complète.

Les scripts ne changent ni pare-feu, ni routage, ni services. Ils n'activent pas
de mode promiscuité. Sur un switch, le Debian verra normalement les broadcasts
et son propre trafic, **pas tous les unicasts entre le PC et la PS5**. Une trace
vide n'est donc pas une preuve d'absence d'échanges. IPv6 et les fragments IPv4
ne sont pas décodés dans cette version.

## 1. Préparer un paquet sans toucher au jeu

Depuis la racine du dépôt, sur le PC :

```powershell
python -m unittest discover -s tests/lan_bridge -v
python -B tools/lan_bridge/session.py --demo
python -B tools/lan_bridge/campaign.py --demo
python tools/lan_bridge/package.py --output .lan-bridge-local/t5zr-lan-campaign-03.zip
```

Une archive existante est refusée : choisir un autre nom pour un nouveau paquet.
Le script affiche son SHA-256. Les captures et la configuration locale doivent
rester dans `.lan-bridge-local/` ou `tools/lan_bridge/runs/`, ignorés par Git.

Le serveur n'a pas besoin des fichiers du jeu. Copier l'archive par SSH/SCP avec
un compte ordinaire. Exemple à adapter :

```powershell
scp .lan-bridge-local/t5zr-lan-campaign-03.zip utilisateur@IP_DEBIAN:~/t5zr-lan-campaign-03.zip
ssh utilisateur@IP_DEBIAN
```

Dans la session Debian, choisir un nouveau dossier pour ne rien remplacer :

```bash
if test -e "$HOME/t5zr-lan-bridge-prototype"; then
  printf '%s\n' 'Dossier déjà présent : choisir un nouveau nom avant de continuer.'
  exit 1
fi
python3 -m zipfile -e "$HOME/t5zr-lan-campaign-03.zip" "$HOME/t5zr-lan-bridge-prototype" || exit 1
cd "$HOME/t5zr-lan-bridge-prototype" || exit 1
python3 tools/lan_bridge/check.py --json
python3 -m unittest discover -s tests/lan_bridge -v
mkdir -p runs
```

La commande de test inclut un aller-retour UDP local de données synthétiques.
Sur Linux root, elle vérifie aussi la capture réelle de datagrammes synthétiques
sur le loopback ; ce test est ignoré avec un compte ordinaire.
Elle ne contacte ni PS5, ni serveur de jeu. Un résultat `permission_denied` pour
les raw sockets au diagnostic est normal avec un compte non privilégié.

Vérifier la charge et `memory.available_bytes` avant de capturer. Fermer le
prototype après chaque expérience ; aucun service permanent n'est nécessaire.
Tous les fichiers créés restent dans le dossier prototype et l'archive copiée,
y compris les caches Python produits par les tests.

## 2. Préparer la PS5

1. Dans **Paramètres > Réseau > État de la connexion > Afficher l'état de la
   connexion**, relever l'IPv4. Vérifier qu'elle est toujours sur le même LAN
   que le PC et le Debian ; l'adresse DHCP peut changer.
2. Sur la tuile BO1, relever la version du jeu et préciser si la version lancée
   est **PS5 native** ou **PS4 exécutée sur PS5**. Relever aussi le titre exact.
3. Lancer BO1, ouvrir **Zombies**, puis l'option de partie en **LAN / réseau
   local** si elle est proposée. Relever le libellé exact s'il diffère.
4. Pendant la première capture, ouvrir la liste des parties LAN et relancer sa
   recherche trois fois, à environ cinq secondes d'intervalle. Conserver cet
   écran ouvert une vingtaine de secondes, puis revenir au menu précédent.
5. Lors d'une seconde capture distincte, créer une partie LAN Zombies si le jeu
   le permet. Essayer Kino avec une nouvelle partie et relever à quel moment
   le lobby ou la partie est ouvert. Ne pas réutiliser une partie importante.

Ne modifier ni DNS, ni MTU, ni routeur pour ce premier test. Aucun logiciel ni
code à installer sur la PS5. Si Zombies ne présente pas d'option LAN, **relever
ce fait et s'arrêter à ce jalon** ; les menus multijoueur et Zombies ne prouvent
pas les mêmes capacités réseau.

## 3. Capturer la découverte PS5

Le diagnostic `check.py` donne les noms d'interfaces. `ip -brief -4 address` sur
Debian permet de choisir celle qui porte son adresse LAN. Dans les commandes
suivantes, remplacer les variables par les adresses du laboratoire :

```bash
PS5_IP=192.168.1.10
PC_IP=192.168.1.20
LAN_INTERFACE=enp1s0
sudo python3 tools/lan_bridge/capture.py --interface "$LAN_INTERFACE" --host "$PS5_IP" --duration 90 --output runs/ps5-search-01.jsonl
```

Exécuter maintenant la recherche de parties sur la PS5, puis attendre la fin
ou utiliser Ctrl+C. Après la capture, le journal créé par sudo est privé au
compte root ; pour l'analyser sans sudo et le rapatrier, transférer uniquement
ce fichier précis à l'utilisateur connecté :

```bash
sudo chown "$(id -u):$(id -g)" runs/ps5-search-01.jsonl
python3 tools/lan_bridge/analyze.py runs/ps5-search-01.jsonl
```

Répéter avec `runs/ps5-host-01.jsonl` pour la création d'une partie PS5.
Noter les heures des actions. Dans le rapport de recherche, les routes vers
une adresse broadcast et leurs ports de destination sont des candidats de découverte à
examiner ; **un port observé n'est pas automatiquement le bon protocole**.

Les journaux conservent la charge utile exacte en base64, l'heure, les adresses
et les ports. Ils peuvent contenir des identifiants de session : garder les
fichiers en privé. Les nouveaux fichiers utilisent le mode Unix 0600.

## 4. Préparer le côté Plutonium

Sur le PC, avec le client officiel et une nouvelle session privée de test :

1. Relever dans la console `shortversion`, `net_port` et `mapname`.
2. Vérifier le fonctionnement LAN/direct de cette version avec un autre client
   Plutonium si disponible. Cela constitue le témoin positif avant la PS5.
3. Capturer séparément le trafic visible du PC, avec `--host "$PC_IP"`, pendant
   l'ouverture d'un lobby puis d'une partie Kino. Si seul le PC est en ligne,
   le serveur Debian ne verra pas nécessairement le trafic utile ; ne pas
   déduire d'une trace vide que le PC n'écoute pas.

Ne pas appliquer les réglages T4/WaW `com_oldProtocol` ou `com_useRawUDP` à T5.
Ne pas forcer le numéro de protocole. Le port doit être **mesuré** : la doc T5
mentionne 4976 pour le client, mais un autre port peut être utilisé.

Pour obtenir un témoin local plus complet, une capture sur le PC lui-même via
Wireshark/Npcap, s'ils sont déjà disponibles, peut utiliser ce filtre de capture :
`udp and host IP_DU_PC`. Enregistrer le fichier PCAPNG séparément. L'analyseur de
ce prototype lit **ses JSONL**, pas directement les fichiers PCAP/PCAPNG.
Il n'installe aucun pilote de capture Windows.

## 5. Relayer seulement après avoir identifié les ports

Laisser l'hôte Plutonium prêt dans une nouvelle session privée. Sur Debian,
renseigner le port UDP **de destination** des requêtes broadcast PS5 observées
(pas leur port source) et le `net_port` réel du PC :

```bash
read -r -p 'Port de découverte PS5 observé : ' PS5_PORT
read -r -p 'net_port Plutonium observé : ' T5_PORT
python3 tools/lan_bridge/check.py --listen-port "$PS5_PORT" --json
ss -lun
python3 tools/lan_bridge/relay.py --listen 0.0.0.0 --listen-port "$PS5_PORT" --client "$PS5_IP" --target "$PC_IP" --target-port "$T5_PORT" --duration 120 --output runs/relay-01.jsonl
```

Le diagnostic de port ne vérifie que le loopback à cet instant ; `ss -lun` et le
résultat de démarrage du relais complètent la vérification. Si le port est déjà
occupé par l'application existante, arrêter l'essai et relever le conflit.
Ne pas arrêter cette application ni libérer son port pour le prototype.

Sur la PS5, relancer la recherche LAN. Si une partie apparaît, relever son
nom et tenter une seule connexion sur cette session de test. Noter l'erreur
exacte ou l'étape atteinte. Si elle n'apparaît pas, terminer et analyser :

```bash
python3 tools/lan_bridge/analyze.py runs/relay-01.jsonl --json
python3 tools/lan_bridge/analyze.py runs/ps5-search-01.jsonl --compare runs/ps5-host-01.jsonl
```

Si les paquets sont dirigés vers le Debian mais bloqués par un pare-feu, relever
le problème avant tout changement. Les règles utiles seraient limitées aux
IP/ports mesurés ; aucune ouverture Internet ou redirection de routeur n'est
nécessaire pour un test sur le même LAN.

## Lire les résultats et décider de la suite

| Observation | Conclusion permise / prochaine étape |
|---|---|
| Aucun paquet capturé | Vérifier écran LAN, interface, IP, isolation Wi-Fi et visibilité du switch. |
| `client_to_target > 0` | Des datagrammes PS5 ont été transmis au port PC ; aucune preuve de réponse. |
| `target_to_client > 0` | Le port PC a répondu et la réponse a été envoyée vers la PS5. |
| `dropped_new_endpoint > 0` | La limite de ports sources est atteinte. Vérifier les flux de la console avant de réessayer avec `--max-client-ports 2`. |
| Partie affichée | Découverte partiellement comprise ; chargement de partie toujours à vérifier. |
| Chargement puis déconnexion | Étudier les formats de session et d'état réseau ; conserver les deux traces. |
| Partie stock réellement jouable | Tester la stabilité avant d'ajouter T5ZR et une reprise de sauvegarde. |

Le relais change l'adresse et le port source. Il ne réécrit pas les adresses
embarquées, identifiants de session, tailles de champs, compression ou états
réseau. Chaque port source admis utilise une socket distincte vers la même
cible. Un changement du port de destination sort du périmètre. Aucune découverte ne
garantit le chargement d'une partie, et aucune trace seule ne prouve le crossplay.

Les champs ASCII et l'en-tête `ffffffff` sont des **indices observés**, pas une
spécification PS5. Aucune sonde `getinfo`, annonce de session ou paquet de
connexion inventé n'est envoyé par les outils. Les versions Plutonium récentes
ont changé le protocole SP, notamment les limites d'armes ; changer uniquement
un numéro de protocole ne démontre pas la compatibilité.

Pour la prochaine passe, conserver : version PS5/PS4 exacte, build Plutonium,
`net_port`, carte, heures et actions, rapports JSON, traces brutes privées et
texte d'erreur. Les références publiques ne suffisent pas encore à écrire un
traducteur d'état réseau validé.

## Arrêt et retour arrière

Ctrl+C arrête le relais ou la capture, ferme ses sockets et écrit un résumé.
Les limites arrêtent aussi automatiquement les processus. Rien n'est lancé
au démarrage du serveur. Après l'arrêt, seuls les fichiers du dossier de test
restent ; aucune désinstallation système n'est requise.

## Références de recherche

- [Plutonium r4811 : LAN et connexion directe T5 SP/MP](https://plutonium.pw/docs/changelog/#r4811)
- [Configuration serveur T5 et note sur le port client](https://plutonium.pw/docs/server/t5/setting-up-a-server/)
- [Plutonium r5346 : changement du protocole SP T5](https://plutonium.pw/docs/changelog/#r5346)
- [Classics : composant Xenia du crossplay MW2, relais/hôte non publiés](https://github.com/Classicsgg/xenia-classics-crossplay)
- [Notes de protocole MW2/MW3 PS3, références backend uniquement](https://github.com/elliot1377/mw2-ps3-server/blob/main/docs/PROTOCOL.md)
- [KisakBlack : PC MP, pas une spécification PS5 Zombies](https://github.com/SwagSoftware/KisakBlack)
