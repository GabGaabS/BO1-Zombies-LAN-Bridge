# BO1 Zombies sur PS5 native et Plutonium T5

> **Carnet des essais du 21 au 26 décembre 2026.** Les sections regroupent les expériences par sujet, avec des étapes et des hypothèses parfois dépassées. Commencer par le [bilan et les limites](RESULTATS.md). Les outils de transfert de journaux restent facultatifs. Ne jamais publier les fichiers générés ni les données de session.

**Les deux PC ont atteint 2/4 par invitation en mode connecté. En [LAN isolé](#création-et-publication-du-salon-sur-les-deux-pc), le portable trouve le salon et le fixe reste à 1/4.** Lors des essais PlayStation précédents, la console a affiché le dédié à 0/4 et à 1/4 ainsi que le salon privé à 1/4 et à 2/4. Après sélection, elle a indiqué « La session de jeu n’est plus disponible ». [PlayStation France](https://www.playstation.com/fr-fr/games/call-of-duty-black-ops/) indique que le multijoueur prend en charge les PS4 et PS5 entre elles et exclut le jeu avec les autres plateformes. La page ne détaille pas le LAN Zombies.

**[Essai PC → PC avec la fiche native du salon connecté](#test-pc-vers-pc-sur-le-salon-connecté)** · Le portable a trouvé Kino à 1/4. Après confirmation, la connexion a expiré. Le journal du fixe ne montre aucune demande de place.

### Où s’arrête la connexion ?

Le test à deux PC donne accès à la fiche d’un groupe créé par le jeu, avant le chargement de Kino. Cette fiche permet de travailler sur la découverte PlayStation. Les échecs observés ne se produisent toutefois pas au même endroit.

| Trajet | Dernier fait vérifié | Question ouverte |
| --- | --- | --- |
| Invitation Amis entre PC connectés | Trois séquences du journal hôte contiennent l’invitation, la demande de place et l’admission. Le compteur a atteint 2/4. | Le groupe LAN utilise-t-il le même trajet réseau ? |
| Deux PC en LAN | Après `CL_ConnectParty`, le portable signale une adresse en attente puis l’expiration du socket. Le fixe reste à 1/4. | Pourquoi la destination ne devient-elle pas utilisable sur le portable ? |
| Portable LAN vers fixe connecté, fiche PC intacte | Un serveur, un joueur. Après confirmation, [les deux compteurs UDP sont restés inchangés](#compteurs-simultanés-du-fixe-et-du-portable). Le fixe est resté à 1/4. | Le portable attend-il encore une adresse utilisable ou tente-t-il une autre destination ? |
| PlayStation vers salon connecté via le relais | Le fixe a répondu `bad_security_id` avec une fiche publique sans invitation native. Le même refus apparaît avec la fiche native traduite. | Quelle différence subsiste entre l’invitation Amis et la découverte LAN ? |
| PS5 vers salon LAN isolé du fixe | La PS5 affiche **T5ZR-LAN, Kino, 1/4**. Pendant [l’essai avec témoin](#essai-ps5-avec-témoin), Windows a signalé six arrivées sur 3074, sans rejet observé. Aucune lecture correspondante attribuée au jeu, aucun retour au relais en 15 s. | Pourquoi les lectures diffèrent-elles entre les deux modes du client ? |
| [PS5 vers le groupe connecté à 2/4](#t5zr-amis) | La PS5 voit le salon. Plutonium lit sept messages et répond sept fois. Le relais relève `bad_security_id`. Après la bascule, un invité PC peut revenir et deux fiches LAN portent la même référence. | La session annoncée en LAN correspond-elle à celle que le client connecté accepte pour une entrée ? |

L’analyse statique de BO1 PC avec REA et Ghidra identifie deux attentes. Le client attend que l’adresse de l’hôte soit prête. Il peut alors écrire `Asking if another party has room for …` et préparer `joinParty`. Cette ligne seule ne prouve aucun envoi. `connect timeout after …` correspond à l’attente ultérieure. Le rapport sépare désormais ces étapes de la réception d’une demande côté hôte et de l’admission d’un membre. Les marqueurs absents dépendent aussi du niveau de journalisation.

Dans le code PC étudié, le client prépare une demande en 3141 et l’hôte compare la version de la demande à 3141. La découverte PlayStation utilise 3145. On ignore quelle version une PlayStation enverrait à cette étape. Aucun refus `partyJoinFailedWrongNetcode` n’a été observé dans cette série. La passerelle ne change aucun contrôle d’admission.

**English summary.** In three successful online PC invitations, the host recorded the invite, a request for a slot and member admission. In isolated PC LAN trials the laptop called `CL_ConnectParty`, then reported a socket timeout before any observed room request. In the previous PlayStation test the connected desktop actually replied `bad_security_id` through the relay. These results identify different failure points. The PC build checks 3141 when processing a party request. Only the discovery version, 3145, is known for the console. No cross-platform admission has been observed.

### Passerelle du salon LAN avant la manche

**Derniers résultats en jeu.** La PS5 a affiché en unicast la fiche complète de 260 octets issue du salon actif. Dans les trois essais, X a produit « La session de jeu n’est plus disponible ». Les observations diffèrent selon le trajet.

| Trajet | Observation | Limite de la mesure |
| --- | --- | --- |
| Direct | La fiche indiquait le port 3074 du fixe. | La passerelle ne voyait pas le trafic après X. |
| Relais LAN | Le relais a répondu à une vérification d’adresse et transmis une demande de 16 octets au port 3074 du fixe. Aucune réponse reconnue dans la fenêtre de 15 s. | L’envoi local ne prouve pas une lecture par BO1. |
| Relais vers la boucle locale | Le relais a écarté six messages sans envoyer de confirmation d’adresse. Aucune demande transmise au jeu. | Le trajet vers la boucle locale reste à vérifier. Le contenu des six messages est inconnu. |

**Traduction actuelle.** `party_codec.py` accepte la recherche console observée avec sa somme de contrôle. Il extrait la demande de groupe `2getinfo xxx` pour le port de jeu du fixe, puis transforme la réponse native 3141 en annonce 3145. Il contrôle la carte, le mode, la capacité et la route PC de 25 octets. L’adresse de destination de 37 octets reste expérimentale. Le profil complet conserve en mémoire les deux champs d’invitation fournis par BO1, sans les modifier ni les afficher. L’aperçu public omet les trois champs privés. La passerelle ne traduit pas la négociation de session ni les messages de partie.

**Ce qui change après les trois essais.** Le sélecteur demande désormais au système un port UDP temporaire pour chaque essai console. Il utilise ce même port dans la fiche et dans le contrôle d’adresse. Il réserve 15 secondes sur les 120 secondes du test et vérifie l’hôte avant chaque transfert. Le premier message de session reste intact. Le relais écarte les répétitions avant la première réponse et les compte séparément. Un premier retour inattendu du PC est classé sans être transmis. Ces changements ont été vérifiés hors jeu.

Le bilan distingue `no_host_reply_observed`, `other_port_only`, `first_reply_not_forwarded` et le refus explicite `bad_security_id`. L’ancien socket connecté masquait les autres ports. Le nouveau contrôle de boucle locale les compte sans les relayer. `peak_check_ms` mesure la vérification la plus lente de l’hôte pendant le relais. Les événements du journal sont limités à la fenêtre qui suit l’annonce. Ils ne permettent pas d’identifier un joueur. Les indicateurs `join_received` et `member_accepted` distinguent la demande de place et l’admission. Seul un compteur concordant dans les deux jeux confirmerait le 2/4.

**Contrôle du nouveau relais.** Le fixe a reconstruit 260 octets depuis sa fiche réelle à 1/4. La fenêtre suivante de 120 s s’est terminée sans envoi à la console. L’ancien bilan ne permet pas de savoir si une recherche était absente, invalide ou trop tardive. Aucun nouvel échec de connexion ne peut en être déduit. Le sélecteur distingue désormais ces cas pour le seul appareil désigné. Un test UDP sur la boucle locale avec deux applications simulées a vérifié deux allers-retours sur des ports éphémères, sans solliciter le jeu.

**Comparaison des réessais sur PS5.** Les deux essais suivants ont affiché le salon. Une recherche par essai a donné lieu à une annonce de 260 octets. La passerelle a envoyé une confirmation d’adresse, puis reçu six copies identiques de 16 octets. Le port temporaire pouvait changer entre les essais. Sur chaque essai, le relais a utilisé un seul socket connecté à la boucle locale du fixe sur 3074.

| Mode | Demandes envoyées au fixe | Retours sur ce socket en 15 s | Plus longue vérification de l’hôte |
| --- | ---: | ---: | ---: |
| `--console-loopback` | 1 | 0 | 43 ms |
| `--console-loopback-retries` | 6 | 0 | 54 ms |

La PS5 a signalé la session indisponible dans les deux cas. Le fixe a confirmé 1/4 après les essais. Les deux ports 3074 et 28964 étaient liés à toutes les interfaces IPv4. Le seul marqueur relevé, `direct_received`, est compatible avec la demande de contrôle du sélecteur. Aucun `join_received` ni `member_accepted` relevé. Le résultat ne permet pas de confirmer la lecture des demandes par BO1, un éventuel retour depuis un autre port ou un problème de chiffrement. Le relais ne génère aucun réessai.

**Recherche d’un port de retour différent.** Dans le code PC, REA et Ghidra montrent une recherche de port libre au démarrage sur 100 candidats au maximum. La lecture ultérieure des ports UDP du seul jeu actif donne 3074 et 28964. Les fonctions d’envoi et de réception étudiées accèdent au même champ de socket. Ces observations ne suffisent pas à attribuer un datagramme au jeu.

Le [comportement du socket UDP connecté sous Windows](https://learn.microsoft.com/fr-fr/windows/win32/api/winsock2/nf-winsock2-connect) limitait la mesure précédente aux retours du port prévu. Le relais utilise désormais un socket non connecté lié à la boucle locale, sur un port temporaire fixe pour la durée de l’essai. Seul un retour de la boucle locale sur 3074 peut être transmis. « other_ports » dénombre les autres ports source locaux. « lan_returns » compte les messages de l’IPv4 du fixe reçus par le port LAN annoncé. Les deux compteurs distinguent les ports 3074 à 3173, 28960, 28964 et regroupent les autres sous « other ». L’outil ne sonde aucun port supplémentaire. Un retour envoyé à une troisième destination reste invisible. Le contrôle par sockets temporaires a réussi.

**Essai sur PS5 avec les deux compteurs actifs.** Le salon est apparu à 1/4. Après sélection, le relais a envoyé une confirmation d’adresse et transmis les six demandes identiques de 16 octets sur la boucle locale vers UDP 3074. Sur 15 secondes, aucun retour n’a atteint le socket local depuis 3074 ou un autre port. Aucun datagramme de l’IPv4 du fixe n’est arrivé sur le port annoncé côté LAN. Le seul marqueur relevé était `direct_received`, compatible avec la vérification du profil. La console a indiqué que la session n’était plus disponible. Une lecture du jeu après l’essai confirme 1/4 et seulement deux ports UDP ouverts par le processus, 3074 et 28964. Cette mesure ne permet pas de savoir si le jeu a lu les six messages ou envoyé une réponse à une autre destination.

**Analyse locale.** Les trois derniers journaux LAN du profil de test indiquent un socket de jeu lié à 28964 et trois ouvertures du port de session 3074 par démarrage. Deux groupes de code du lanceur commun consultent `com_useRawUDP`. L’analyse statique montre aussi une sauvegarde et un rétablissement de sa valeur autour d’une opération. La valeur lue au menu ne démontre donc pas comment chaque datagramme est traité. Les fichiers PlayStation disponibles localement ne fournissent pas de code de session exploitable pour comparer la branche console.

**Vérification hors jeu.** Depuis la racine du projet ou de l’archive extraite, la première commande utilise uniquement des données fictives. La seconde teste aussi le relais avec des sockets simulés. Aucune des deux ne demande de lancer BO1.

```powershell
python -B tools/lan_bridge/session.py --party-demo
python -B -m unittest discover -s tests/lan_bridge -p "test_console_party.py" -v
```

**English — pregame LAN bridge.** The PS5 displayed the live PC lobby at 1/4 using a 260-byte unicast listing. Selection failed in all three trials. Direct traffic after selection was unobserved. The LAN relay acknowledged an address check and forwarded a 16-byte request to the desktop session port, with no recognized reply within 15 seconds. The loopback trial discarded six messages before address confirmation and sent nothing to BO1. It did not test the host’s loopback response. The earlier online lobby rejection does not establish the cause here.

The bridge translates the console search into the PC party query and the 3141 PC listing into a 3145 discovery reply. The two game-issued invitation values stay opaque. It converts the 25-byte PC route into an experimental 37-byte route. No session or gameplay translation is established. The new relay requests a temporary port, distinguishes rejected first replies from silence and reports host log markers only for the current window. An address check or a host reply alone cannot establish admission. The two commands above run offline. The demo stops at the handoff to the game.

The new relay built a 260-byte listing from the live PC lobby at 1/4. The subsequent 120-second window ended without a listing being sent. This was not a new join attempt. The selector now distinguishes missing, invalid and late searches. Two round trips passed over real loopback UDP sockets with a simulated client and server on temporary ports.

In two subsequent live PS5 trials the listing appeared, the relay answered an address check and received six identical 16-byte requests per trial. Forwarding only the first request and then allowing all five client retries in the second trial both resulted in zero replies on the connected loopback socket within 15 seconds. The host still reported 1/4. The socket cannot observe replies from another port. Application receipt, the cause of the silence and cross-platform admission remain unconfirmed. The revised relay binds an unconnected loopback socket. It counts other local source ports and PC returns on the advertised LAN socket separately without forwarding them. The real-socket test passed locally. In a subsequent live PS5 trial the listing appeared at 1/4 and the relay forwarded all six 16-byte requests to loopback port 3074. No reply from 3074 or another local port reached the loopback socket within 15 seconds. The advertised LAN socket also saw no datagram from the PC address. The console reported the session was unavailable. The PC still reported 1/4 and its process held UDP ports 3074 and 28964. Application receipt and traffic addressed elsewhere remain unknown.

### Distinguer une émission d’une lecture par le jeu

**Mesure sur T5 r5417.** Le fixe a confirmé Kino à 1/4 avec `systemlink 1`, `onlinegame 0` et `com_useRawUDP 1`. Une annonce de 260 octets a rendu le salon visible sur PS5. Après X, le relais a confirmé l’adresse puis transmis six demandes identiques de 16 octets au port 3074 du jeu sur la boucle locale. Elles se sont espacées d’environ une seconde. Il restait près de dix secondes après la dernière. Aucun retour n’a atteint le relais, y compris depuis un autre port. La Play a indiqué « La session de jeu n’est plus disponible ». Aucun marqueur d’admission dans le journal.

Le compteur Windows a reconnu ses deux lectures d’étalonnage, puis compté zéro réception attribuable au jeu depuis le port réservé. Dans un essai séparé avec `--receive-control`, une demande de réglages de 14 octets au port **28964** a produit un `connectRes` valide et le compteur a détecté une lecture de taille différente de 16. Ce contrôle confirme que le compteur peut voir le processus du jeu sur ce trajet. Il reste impossible de conclure à l’absence de lecture sur **3074**.

Lors d’un premier contrôle sur le PC seul à `com_useRawUDP 0`, les deux ports restaient liés au même processus et le groupe à 1/4. La demande de réglages sur 28964 a expiré sur la boucle locale et via l’adresse LAN du fixe. L’essai PS5 ci-dessous vérifie séparément le trajet de session.

Le relais vérifie lui-même le salon par `connectReq` sur UDP 28964 avant les transferts. Une ligne `Received connectReq` peut donc provenir de ce contrôle. Le nouveau bilan sépare les vérifications réussies après l’annonce (`host_checks_ok`) des lignes d’origine inconnue (`unattributed_connect_req_lines`). Une écriture tardive du journal empêche de déduire un nombre de requêtes externes par soustraction.

Dans le binaire T5 examiné avec Ghidra, la ligne `recv:` du chemin de traitement des commandes est conditionnelle. Elle intervient après la lecture et le début du traitement du message. `showpackets` ne donne donc pas un compteur fiable des appels système du port 3074. Le chemin de réception du routeur peut lire plusieurs datagrammes avant de rendre la main. Aucun de ces constats statiques ne prouve l’exécution de ce chemin pendant le dernier essai.

Les nouveaux champs `timing.first_send_delay_ms`, `timing.to_pc_ms`, `timing.end_ms` et `timing.after_last_send_ms` distinguent l’attente initiale, les envois relatifs au premier, la fin de l’observation et le temps restant après le dernier envoi. `loopback_other_address`, `lan_other_address` et `unexpected_client_port` comptent les rejets sans afficher les adresses. Ces compteurs ne changent aucune règle de transfert.

#### Contrôle Windows facultatif

L’observateur [receive_observer.cpp](../tools/lan_bridge/receive_observer.cpp) est distinct du raccourci de jeu en ligne. Compilation depuis une invite développeur x64 avec le SDK Windows 11, à la racine du dépôt.

```bat
cl /nologo /std:c++17 /EHsc /O2 /W4 /MT /Fe:BO1-Receive.exe tools\lan_bridge\receive_observer.cpp advapi32.lib ws2_32.lib iphlpapi.lib
```

Le programme nécessite des droits de trace Windows. L’option `--calibrate` seule utilise deux sockets temporaires sur la boucle locale, sans jeu. Le mode complet exige le profil LAN de test et les ports 3074 et 28964 détenus par le même processus Plutonium. Garder le sélecteur et BO1 sous le compte habituel.

1. Sur le fixe, préparer le salon LAN Kino à 1/4. Dans un terminal normal, lancer `python -B tools/lan_bridge/lan_menu/select_host.py $PROFIL $IP_FIXE $IP_PS5 --console-receive $NOM`.
2. Pendant les 90 secondes d’attente, lancer dans un terminal administrateur du même compte `.\BO1-Receive.exe --watch PORT`, avec le seul numéro temporaire affiché par le sélecteur. Le programme vérifie le processus du jeu, le propriétaire du port réservé et l’événement local de synchronisation.
3. Le témoin doit reconnaître des lectures de 16 puis 37 octets sur la boucle locale avec un tampon de 128 octets. S’il échoue, aucune fiche ne part. Attendre « En attente d’une recherche LAN » dans le sélecteur avant toute action sur la console. L’essai réserve au maximum 110 secondes, dont 15 secondes pour le relais. Les six demandes éventuelles proviennent de la console.
4. Comparer les envois du relais aux réceptions de 16 octets observées dans le contexte du jeu. L’observateur s’arrête à la fermeture du port réservé ou après 120 secondes. Une interruption, un changement de propriétaire, une perte d’événements ou un étalonnage invalide rendent la mesure non concluante.

**Portée.** La nouvelle version active les événements de métadonnées Windows Kernel-Network 43 et Winsock-AFD 3004, 1033, 1009 et 1015, version 0, à l’échelle de la machine pendant la mesure. Le lecteur filtre en mémoire sur la boucle locale et les ports source réservés. Pour l’événement 43, il vérifie aussi le port de destination. Il ne lit aucun contenu des paquets et ne crée aucun fichier ETL. Le compteur `unattributed` isole les lectures correspondant à la source mais attribuées à un autre contexte. [Windows peut attribuer un événement Winsock à un thread système](https://learn.microsoft.com/en-us/windows/win32/winsock/control-of-winsock-tracing). Une lecture ne prouve ni le traitement du contenu ni une place accordée au joueur.

Pour contrôler uniquement le port de jeu, remplacer `--console-receive` par `--receive-control` et démarrer le même observateur. Le sélecteur attend la réponse exacte du salon choisi sur 28964. Cette opération ne publie aucune fiche.

#### Transport de l’hôte après publication

L’option expérimentale `--console-switch` remplace `--console-receive` dans la procédure ci-dessus. Elle attend un changement manuel sur le profil LAN isolé. Elle ne modifie aucun réglage elle-même.

1. Sur le fixe, confirmer le salon à 1/4 avec `com_useRawUDP 1` et `exec zrfront.cfg`. Démarrer le sélecteur et le compteur comme ci-dessus.
2. Ouvrir la liste sur la console. Laisser le salon sélectionné sans appuyer sur X ni actualiser.
3. Après l’annonce, sur le fixe, saisir `com_useRawUDP 0` puis `exec zrfront.cfg`. Attendre la confirmation du sélecteur. Après l’annonce, les contrôles vérifient le nouveau relevé du groupe et le propriétaire des deux ports avec [GetExtendedUdpTable](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getextendedudptable). Cela évite de solliciter 28964 pendant la mesure.
4. Appuyer une fois sur X uniquement après confirmation. En cas d’expiration ou d’échec, quitter la liste. Une fois la mesure finie, rétablir `com_useRawUDP 1` et relire le groupe. Le relais garde les datagrammes de session intacts.

**Résultat sur T5 r5417, 25 décembre 2026.** La première recherche n’a obtenu aucune fiche native. Lors de la deuxième, il restait moins de 15 s après la demande de la PS5. Le relais n’a donc rien transféré au jeu. Seul le troisième essai permet de comparer les réglages.

La PS5 a affiché la fiche de 260 octets à 1/4. Un signal sur le fixe a indiqué quand appuyer sur X après confirmation du passage à 0. Les sept contrôles du groupe et des ports ont réussi. Après confirmation d’adresse, le relais a envoyé six messages identiques de 16 octets vers UDP 3074 aux instants 0, 1 008, 2 012, 3 010, 4 011 et 5 012 ms. Il restait 9 987 ms après le dernier envoi. Aucun retour sur les deux sockets observés, aucun marqueur d’admission et aucune lecture correspondante attribuée au jeu par le compteur étalonné. La PS5 a signalé la session indisponible. Après retour à 1, le relevé du groupe et une nouvelle fiche native ont confirmé 1/4.

La bascule après publication ne suffit pas dans ce salon. Pour distinguer une demande non lue d’une demande lue sans réponse, il manque une lecture témoin réussie sur le port de session 3074. Le compteur à zéro ne tranche pas entre les deux.

**English summary.** On r5417 the PS5 saw a 260-byte listing for Kino at 1/4. After the address check, the relay forwarded all six identical 16-byte requests to UDP 3074 over loopback. No replies reached the relay in 15 seconds. The calibrated Windows observer saw zero matching receives in the game process. A separate `--receive-control` trial sent a 14-byte settings request to UDP **28964**, received a valid `connectRes` and counted one receive of a size other than 16. This validates the control path only. Zero remains inconclusive on **3074**. The observer filters AFD event 1009 metadata in memory and writes no trace file.

**Live `--console-switch` trial, 25 December 2026.** Keep `com_useRawUDP 1` through discovery. Once the listing appears, set 0 and run `exec zrfront.cfg` on the isolated host. Wait for the selector to confirm the same 1/4 lobby and ownership of both UDP ports before pressing X. Restore 1 after the trial.

Two preliminary runs produced no session transfers due to a missing native listing and a late request. In the complete trial, the PS5 saw the 260-byte listing and reported the session unavailable. The relay forwarded six identical 16-byte requests unchanged over 5,012 ms. Neither monitored socket received a reply in the 15-second window. All seven host checks passed. The log showed no admission and the calibrated observer attributed no matching reads to the game. After restoring 1, both a fresh status read and a native listing confirmed 1/4. Switching an existing lobby after discovery did not resolve the failure. A positive receive control on UDP 3074 is still missing.

#### Témoin local sur les deux ports

Sur le fixe en LAN à 1/4, `com_useRawUDP 1`, une demande de réglages de 14 octets a été envoyée à chaque port par une source exclusive différente. Le jeu devait répondre sur 28964 avec le bon nom de salon avant que le contrôle sur 3074 puisse partir. Aucune annonce LAN, aucun essai de connexion PS5.

| Port visé | Arrivée UDP Windows | Indication AFD | Rejet AFD observé | Lecture de 14 octets attribuée au jeu | Retour au sélecteur |
| --- | ---: | ---: | ---: | ---: | --- |
| 28964 | 1 | 1 | 0 | 1 | `connectRes` validé |
| 3074 | 1 | 1 | 0 | 0 | Aucun en 2 s |

L’étalonnage a retrouvé les deux arrivées, les deux indications et les lectures de 16 et 37 octets. Aucun événement de lecture concernant les deux sources n’a été attribué à un autre contexte. Le test confirme le trajet local jusqu’à Windows sur 3074. La commande de réglages appartient au port de jeu. Rien ne garantit qu’un port de session y réponde.

L’analyse statique du client PC avec REA et Ghidra retrouve deux boucles qui consultent `sv_running` en sens opposé. Le dernier relevé du salon donne 1. Dans le chemin étudié, la lecture dépend aussi de la présence du routeur de session et de son état. Le lanceur Plutonium contient une fonction intermédiaire pour `recvfrom` qui choisit entre deux chemins selon le socket. On ignore celui utilisé pour 3074 dans ce salon. Avoir un port lié au processus ne suffit donc pas à établir que celui-ci appelle la lecture.

Pour reproduire le contrôle, compiler le même [observateur](../tools/lan_bridge/receive_observer.cpp) avec `/Fe:BO1-Pair.exe`. Depuis le profil LAN de test, lancer dans un terminal normal

```powershell
python -B tools/lan_bridge/lan_menu/select_host.py $PROFIL $IP_FIXE --receive-pair $NOM
```

Dans les 90 secondes, reprendre les deux numéros affichés dans un terminal administrateur du même compte, dans l’ordre indiqué.

```powershell
.\BO1-Pair.exe --pair $SOURCE_ESSAI $SOURCE_TEMOIN
```

Les deux numéros sont des ports temporaires locaux. Ils ne désignent ni 3074 ni 28964. Écarter le résultat si le sélecteur échoue, si l’observateur sort en erreur ou si le témoin sur 28964 ne montre pas une arrivée, une indication et une lecture de 14 octets.

#### Essai PS5 avec témoin

**Résultat du 26 décembre 2026 sur T5 r5417.** La PS5 a vu la fiche de 260 octets de Kino à 1/4, puis a signalé la session indisponible après sélection. Le fixe a conservé `com_useRawUDP 1`. Une demande de session et cinq répétitions identiques ont été relayées à 0, 1 009, 2 012, 3 001, 4 004 et 5 004 ms. Il restait 9 957 ms après le dernier envoi.

| Source de mesure | Arrivées UDP | Indications AFD | Rejets AFD observés | Lectures attribuées au jeu | Retour au relais |
| --- | ---: | ---: | ---: | ---: | --- |
| Témoin local sur 28964 | 1 | 1 | 0 | 1 de 14 octets | `connectRes` validé |
| Demandes PS5 relayées sur 3074 | 6 | 6 | 0 | 0 | Aucun |

Sur 3074, aucune lecture correspondante dans un autre contexte non plus. Les sept contrôles du salon ont réussi. Aucun retour sur les deux sockets observés, y compris depuis un autre port du fixe, et aucun marqueur d’admission dans le journal. Le relais et le compteur se sont arrêtés. Les six messages sont arrivés dans la pile réseau du fixe. La comparaison ci-dessous confirme des lectures sur **3074** en mode connecté. La couverture du lecteur du profil LAN isolé reste à établir.

**Reproduire la mesure.** Conserver le réglage de transport initial. À la place de la commande de contrôle local, lancer

```powershell
python -B tools/lan_bridge/lan_menu/select_host.py $PROFIL $IP_FIXE $IP_PS5 --console-witness $NOM
```

Utiliser la même commande administrateur `--pair` avec les deux nouveaux numéros. Le sélecteur vérifie le témoin sur 28964. Il réserve l’autre source aux messages de session de la console, sans envoyer de demande de réglages sur 3074. Attendre le signal de recherche avant d’ouvrir la liste LAN. Sélectionner une fois le salon indiqué, sans actualiser ni démarrer la manche. Le relais laisse passer le premier message de session et au plus cinq réessais identiques pendant 15 secondes.

Comparer les envois confirmés du relais aux colonnes `udp`, `indicated`, `dropped`, `16B` et `unattributed` de la ligne 3074. Si les arrivées sont visibles sans lecture, vérifier en priorité le chemin de réception du client. Une lecture sans retour déplace la recherche vers le traitement du message. Un compteur nul seul ne prouve aucun refus.

**English summary.** With the PC hosting an isolated LAN lobby at 1/4, the same 14-byte settings query reached Windows on both ports. Each port had one UDP receive event and one AFD data indication. No AFD drops were observed. Only 28964 had a matching application read and a verified reply. No reply reached the 3074 probe within two seconds. The PC binary has separate polling loops gated by `sv_running` and checks router state before reading. Static analysis cannot establish which checks ran in the live client.

**Live PS5 trial, 26 December 2026.** The console saw Kino at 1/4 and reported the session unavailable after selection. Windows recorded six UDP arrivals and six AFD indications on 3074 for the six relayed 16-byte messages. There were no observed drops, matching reads in any process context, replies to the relay within 15 seconds or admission markers. The independent 28964 control recorded a 14-byte read and a valid lobby reply. The subsequent comparison confirms 3074 reads in the connected profile. Coverage in the isolated LAN profile remains uncertain.

Use `--console-witness` with the paired observer for the next console trial. It verifies the lobby reply on 28964, then uses a separate exclusive source for the console session messages on 3074. Compare the relay send count against UDP arrivals, AFD indications and drops, 16-byte reads and reads in other process contexts. Discard the result if calibration, the 28964 read or the host check fails. No session payload is recorded.

#### Comparer une invitation Amis avec l’essai PS5

**Le premier écart vérifiable concerne la demande de place.** Après l’invitation PC, BO1 a enregistré cette demande puis l’admission. Avec la PS5 et l’hôte connecté, BO1 a lu les datagrammes et répondu, mais le relais a relevé un refus et le journal n’a signalé aucune demande de place. Les compteurs PC ne contiennent pas le corps des messages. Ils ne permettent pas d’identifier un champ à changer dans la fiche.

| Mesure en r5417 | PC invité par Amis | PS5 vers fixe connecté par le relais | PS5 vers fixe LAN isolé par le relais |
| --- | --- | --- | --- |
| Arrivées UDP sur 3074, puis lectures attribuées au jeu | 16 puis 16 | 7 puis 7 | 6 puis 0 |
| Rejets observés par Windows | 0 | 0 | 0 |
| Résultat vérifié | Demande et admission, 1/4 → 2/4 | Sept réponses, statut `bad_security_id` observé, 2/4 → 2/4 | Aucune réponse observée, 1/4 → 1/4 |

Ce tableau compare des essais distincts. Il ne faut pas y ajouter les [compteurs des cartes réseau](#compteurs-simultanés-du-fixe-et-du-portable), qui incluent le trafic après l’admission. Le [trajet PS5 direct](#t5zr-amis) ne passait plus par le relais après la découverte. Son écran d’erreur ne confirme donc pas le même statut.

Dans le bilan d’invitation, `pc` et `comparison` décrivent le relevé courant. `ps5_history` distingue les références historiques `connected` et `isolated_lan`. Le champ de compatibilité `ps5` conserve le relevé isolé, identifié par `ps5_profile`.

Dans les nouveaux bilans du relais, `exchange.bad_security_id.forwarded` compte les réponses classées comme refus et réémises vers la console. `not_forwarded` compte une première réponse de refus observée mais écartée. Ces nombres ne prouvent pas la réception sur la PS5. L’ancien champ `stage` seul indiquait au moins un refus. Il ne permet pas de déduire le statut de chaque réponse de même taille.

L’import de BO1 PC correspond à `recvfrom` par numéro (`WSOCK32.dll`, ordinal 17). Le lanceur Plutonium reconnaît à la fois le nom et `#17`. Dans le chemin examiné avec REA et Ghidra, un test par socket précède le choix du lecteur. Cette observation statique ne dit pas quel lecteur a traité un datagramme particulier.

Le [compteur](../tools/lan_bridge/receive_observer.cpp) associe désormais les indications AFD aux événements de lecture sans adresse (1004, 1006 et 1012 v0) en comparant leur [identifiant de socket Winsock](https://learn.microsoft.com/en-us/windows/win32/winsock/winsock-tracing-event-details) en mémoire. Seuls les nombres sont renvoyés au sélecteur. Aucun identifiant de socket n’est affiché. Une même opération peut apparaître avec et sans adresse. Ne pas additionner ces compteurs. Les appels sans adresse peuvent concerner un autre pair sur le même socket.

1. Utiliser les deux clients connectés sur le même LAN privé /24. L’hôte doit ouvrir une partie privée Kino sans mod de menu, UDP 28960 et 3074. Sur le fixe, relever `logfile`, puis saisir `logfile 2` et `shortversion`. Ne pas inviter tout de suite.
2. À la racine du dépôt, compiler l’observateur avec la même commande que ci-dessus en choisissant `/Fe:BO1-Invite.exe`. Depuis un terminal normal, lancer `python -B -m tools.lan_bridge.observe_invitation $IP_PORTABLE`. Dans un terminal administrateur sur le même compte, exécuter la commande `.\BO1-Invite.exe --invite` avec les trois arguments affichés. Le port temporaire lié à la boucle locale sert de signal de fin, sans envoi.
3. Attendre « PRÊT ». Sur le fixe, inviter le portable une fois depuis Amis. Accepter sur le portable et vérifier le compteur des deux écrans sans démarrer la carte. La fenêtre se termine après une admission, un refus ou 75 secondes. L’observateur Windows a une limite indépendante de 90 secondes après étalonnage.
4. Rétablir `logfile` sur sa valeur initiale. Vérifier le résultat anonyme du journal et les compteurs. Une invitation seule ne prouve aucune admission. Seule la séquence invitation, demande pour un joueur et admission valide la comparaison du journal. Les deux écrans doivent aussi afficher 2/4.

Le compteur UDP cible le trajet portable:3074 vers fixe:3074. Un port différent ou plusieurs sockets observés rendent l’attribution ambiguë. La mesure ne suit ni une adresse publique ni un relais externe. Une invitation réussie sans trafic sur ce trajet n’est donc pas un témoin positif sur 3074. Le test ne transmet aucune donnée de session à la Play.

**English.** The PC game imports Winsock `recvfrom` by ordinal 17. The Plutonium launcher recognizes both the name and the ordinal. The invitation observer checks the private PC pair on UDP 3074, separates addressless socket events and compares the host log with the PS5 baseline. Do not add the two read counts. A different port, multiple endpoints or an indirect route can invalidate attribution. Start the normal selector first, then the elevated observer. Wait for readiness before one invitation, verify 2/4 on both PCs and restore the original logging setting.

#### Résultats sur T5 r5417, 26 décembre 2026

L’invitation Amis a abouti à 2/4 sur les deux PC avant le lancement de la carte. Le journal de l’hôte confirme dans cet ordre l’invitation, la demande pour un joueur et son admission. Les trois ouvertures du port de session sur le fixe utilisaient le Wi-Fi. L’interface virtuelle était réactivée pendant l’invitation.

| Profil du fixe et source | Arrivées UDP 3074 | Indications Windows | Rejets observés | Lectures attribuées au jeu |
| --- | ---: | ---: | ---: | ---: |
| Connecté, invitation du portable | 16 | 16 | 0 | 16 dont une de 16 octets |
| Connecté à 2/4, demandes PS5 relayées sur la boucle locale | 7 | 7 | 0 | 7 |
| Connecté à 2/4, demande locale de réglages | 1 | 1 | 0 | 1 |
| LAN isolé à 1/4, même demande locale de réglages | 1 | 1 | 0 | 0 |
| LAN isolé à 1/4, demandes de la PS5 relayées sur la boucle locale | 6 | 6 | 0 | 0 |

Pendant l’invitation, le compteur a identifié un seul socket, sans autre port observé sur ce trajet. Il a compté 432 débuts d’opération sans adresse, 416 fins avec statut non nul et 16 lectures réussies avec adresse. Un statut non nul n’est pas un compteur de pertes. La longueur de 16 octets ne suffit pas à identifier le contenu d’une demande.

Les témoins locaux envoient la même demande de réglages de 14 octets une seule fois depuis une source réservée sur la boucle locale. Aucun n’a reçu de réponse en deux secondes. Pourtant, en mode connecté, le jeu a bien lu la demande. La boucle locale seule n’explique donc pas la différence. Les deux salons diffèrent aussi par leur création, leur occupation et leur profil. Aucun joueur PlayStation n’a rejoint.

Pour reproduire le contrôle local sur le fixe à 2/4, exécuter `python -B -m tools.lan_bridge.connected_control --confirm-local-settings` puis, dans le terminal administrateur, la commande `BO1-Invite.exe --local` avec le port affiché. Le compteur s’arrête à la fermeture du port source ou après 30 secondes. Il ne faut ni envoyer d’invitation ni toucher à la console pendant ce contrôle.

**English.** Both PCs reached 2/4 via Friends. All 16 inbound UDP datagrams on the tested 3074 route had corresponding game reads, including one 16-byte read. The same 14-byte loopback settings query produced a game read in the connected lobby and none in the isolated LAN lobby. Neither query received a reply. This distinguishes reception from response. It does not isolate a single cause or establish that a console request has the same format as a PC request. The six forwarded console requests reached Windows in the isolated LAN trial, with no corresponding game reads. No PlayStation client joined. To reproduce the connected loopback control, use the commands above at 2/4 and do not send another invitation.

#### Le salon connecté publie-t-il une fiche LAN ?

Une fois l’invitation terminée, garder le groupe privé Kino ouvert et le même hôte. Depuis la racine du dépôt, sur le fixe en mode connecté, lancer une seule fois

```powershell
python -B -m tools.lan_bridge.connected_listing --confirm-connected-kino
```

Le contrôle vérifie que le même client possède les ports UDP 28960 et 3074 et que sa dernière adresse de session correspond à l’interface de jeu. Il envoie une demande de groupe `2getinfo xxx` à l’adresse LAN du fixe. BO1 peut diffuser sa réponse sur le réseau local. Le récepteur écoute sur toutes les interfaces du fixe pour tenir compte d’une éventuelle diffusion via une carte virtuelle. Il accepte uniquement le port du jeu et deux adresses locales vérifiées, celle du jeu et celle de la route de diffusion.

Vérifier la carte, le mode et le nombre de joueurs. `present_unverified` indique seulement que les champs attendus sont remplis. `timeout` signifie qu’aucune réponse reconnue n’est arrivée sur ce socket pendant le délai. C’est le résultat obtenu en configuration connectée normale à 2/4. Ce résultat ne permet pas de déduire ce que fait le lecteur de 3074. Aucune valeur de session n’est écrite ou transférée par cet outil.

**English.** Keep the connected private Kino party open after the invitation. Run the command above on the host. A single query targets the desktop's LAN address on UDP 28960. The game may broadcast its reply on the LAN. The receiver listens across local interfaces and accepts the game port on the verified LAN or outbound broadcast address. Check the map, mode and player count. Field presence does not establish validity. A timeout does not determine whether the client reads UDP 3074. The tool neither logs nor forwards session values.

### Test PC vers PC sur le salon connecté

Le test vérifie si le navigateur LAN de T5 peut rejoindre le groupe connecté avec la fiche 3141 originale du jeu. L’invitation Amis et le salon LAN isolé ont été testés séparément.

**Essai du 26 décembre 2026 sur T5 r5417, deux PC.** Le fixe hébergeait Kino en partie privée à 1/4, sans mod de menu. Après le retour en ligne de l’hôte, le sélecteur a transmis la fiche intacte au portable puis a répondu à sa recherche `getinfo xxx`. Aucune invitation Amis ni manche lancée.

| Étape | Observation |
| --- | --- |
| Recherche sur le portable | Un seul serveur, un joueur. |
| Confirmation avec C puis Y | Le portable a signalé une adresse en attente, appelé `CL_ConnectParty`, puis signalé l’expiration du socket sécurisé, `WSAENETUNREACH` et `EXE_HOSTUNREACH`. L’écran indiquait « La session de jeu n’est plus disponible ». |
| Relecture du fixe | `no_join_marker` sur des lignes complètes, `party_host 1` et `party_playerCount 1`. Aucune demande de place, admission ou erreur `bad_security_id` observée. |

Après l’essai, la route IPv4 du portable vers le fixe était directe sur le LAN /24 et BO1 détenait les ports UDP 3074 et 28964. Les dernières valeurs relevées sur le portable étaient `onlinegame 0`, `systemlink 1` et `com_useRawUDP 1`. Le fixe avait retrouvé `onlinegame 1`, `systemlink 0` et `com_useRawUDP 0`.

L’erreur réseau survient après l’expiration. Le journal seul ne permet pas de savoir si un datagramme de session a quitté le portable.

#### Compteurs simultanés du fixe et du portable

**Deuxième essai, même salon connecté et même fiche native 3141.** PktMon a compté sur chaque carte réseau les datagrammes UDP entre les deux IPv4 privées, tous ports confondus. Aucun contenu de paquet n’a été enregistré. Les nombres ci-dessous sont les variations par étape. Un envoi et la réception correspondante désignent le même datagramme.

| Étape | Fixe émis | Portable reçus | Portable émis | Fixe reçus |
| --- | ---: | ---: | ---: | ---: |
| Fiche initiale, avant R | 1 | 1 | 0 | 0 |
| Recherche R et réponse | 1 | 1 | 1 | 1 |
| C puis Y, jusqu’à « La session de jeu n’est plus disponible » | 0 | 0 | 0 | 0 |

Le fixe a compté deux émissions de 331 octets et une réception de 75 octets. Ces tailles sont celles des compteurs de la carte. Le navigateur a envoyé `getinfo xxx` (15 octets de données UDP) et affiché un serveur à un joueur. Les deux machines ont conservé les mêmes compteurs après confirmation, sans rejet observé. Le journal du fixe indique `no_join_marker` et le salon est resté à 1/4.

La recherche fonctionne dans les deux sens. Aucun envoi direct du portable vers l’IPv4 privée du fixe n’est visible après la recherche. Cette mesure ne couvre ni les autres destinations, ni la boucle locale, ni un arrêt interne au jeu. Elle ne permet pas d’attribuer l’échec à un refus de l’hôte. Le refus `bad_security_id` observé sur le trajet PlayStation reste un cas distinct.

**Contrôle positif entre les deux PC.** Sur le même réseau, le portable a relancé T5 en mode connecté standard, sans le menu LAN. Le fixe est revenu au menu En ligne et a rouvert une partie privée Kino. Le journal a confirmé la création d’une nouvelle session. Le portable voyait le fixe dans Amis, mais l’option pour rejoindre directement était grisée. Depuis le fixe, utiliser **Amis → compte du portable → Inviter à jouer**, puis accepter sur le portable. Les deux écrans ont affiché **Kino à 2/4** avant la manche. Le journal de l’hôte a confirmé, dans l’ordre, l’invitation, la demande pour un joueur et son admission.

Les compteurs étaient à zéro avant l’invitation. Après acceptation, le premier relevé du portable indiquait 13 envois et 11 réceptions. Le trafic a continué tant que le groupe était ouvert. Voici les cumuls lus sur les deux cartes, toujours avec le filtre UDP entre les mêmes adresses privées.

| Machine | Temps relatif au premier relevé du tableau | Émis | Reçus | Rejets observés |
| --- | --- | ---: | ---: | ---: |
| Portable | 0 s | 130 | 128 | 0 |
| Fixe | +0,157 s | 125 | 127 | 0 |
| Fixe | +1,831 s | 128 | 130 | 0 |
| Portable, fin de mesure | +107,983 s | 354 | 352 | 0 |
| Fixe | +109,457 s | 352 | 354 | 0 |

Les cumuls correspondants se retrouvent à moins de deux secondes d’écart. Les horloges et les relevés sont indépendants. L’écart entre les lignes ne mesure ni la latence ni la perte de paquets. Les deux PC ont arrêté PktMon et retiré les filtres temporaires.

Le parcours connecté fonctionne entre ces deux PC. Le profil de l’invité, le menu, la session et la manière de rejoindre ont changé entre les essais. Cette comparaison ne permet donc pas d’isoler une seule cause ni de conclure à la compatibilité avec une PlayStation.

| PC disponibles | Groupe initial sur le fixe | Invité LAN | Résultat à vérifier sur tous les écrans |
| --- | --- | --- | --- |
| Deux | Fixe seul, 1/4 | Portable | Même groupe à 2/4 |
| Trois | Fixe et ami déjà réunis, 2/4 | Troisième PC, hors du groupe | Même groupe à 3/4 |

Utiliser un LAN privé de confiance en /24 et la même version de T5 sur les PC. Vérifier l’IPv4 du portable avant l’envoi. La fiche contient le nom de l’hôte, ses adresses et les données de session. BO1 peut la diffuser sur le LAN. Le sélecteur la transmet uniquement au PC désigné et ne l’enregistre pas. La bascule temporaire peut interrompre le groupe. Ne lancer aucune manche.

#### Lancer le test

1. **Fixe** · Dans Plutonium connecté, ouvrir un salon privé Zombies sur Kino avec le menu standard. Pour deux PC, rester seul à 1/4. Ne plus envoyer d’invitation pendant la mesure.
2. **Portable** · Fermer BO1, extraire le pack invité et lancer `Kino-Portable.cmd`. Avant Zombies, appuyer sur **F9** puis **F5**. Attendre dans « Recherche locale ». Le profil LAN utilise un menu de test séparé, sans synchronisation de journaux.
3. **Fixe** · Ouvrir [Kino-PC.cmd](../Kino-PC.cmd) avec Python 3.10+ installé. Vérifier les valeurs indiquées, noter `logfile`, saisir `logfile 2` puis `shortversion`. Indiquer le nombre de joueurs **déjà présents** et l’IPv4 du portable. Au premier **PRÊT**, copier en une fois la ligne de bascule affichée dans la console du jeu. Elle revient aux trois réglages d’origine après `wait 45`.
4. **Portable** · Au signal **PRÊT · navigateur du portable**, appuyer une fois sur **R**. Quand le fixe indique « Réponse envoyée », ouvrir `Kino-Compteur.cmd`. Exiger **un seul serveur**, le bon nombre initial de joueurs et le salon attendu. Si le résultat est ambigu, annuler avec Échap. Sinon, **C** ouvre la confirmation et **Y** demande au jeu de rejoindre. Annuler tout téléchargement ou changement de mod.
5. **Fixe** · Après la tentative, même en cas d’échec, saisir `party_playerCount;party_host` dans les 60 s suivant la réponse. Comparer les écrans. Sur le portable, lire `party_playerCount` dans la console si le menu masque le nombre de joueurs. Sur le fixe, vérifier `onlinegame 1`, `systemlink 0` et `com_useRawUDP 0`, puis rétablir la valeur initiale de `logfile`. En cas d’interruption, vérifier aussi ces réglages.

Pour créer le pack invité depuis le dépôt ou le ZIP du fixe, choisir un nom de sortie libre. Le portable n’a pas besoin de Python.

```powershell
python -B tools/lan_bridge/lan_menu/run.py --pack-portable Kino-Invite-PC.zip --with-counter
```

Le lancement en ligne de commande remplace le lanceur guidé de l’étape 3. Préparer le journal et les réglages comme indiqué dans [T5ZR-Amis](#t5zr-amis), en gardant le nombre initial choisi. Remplacer l’adresse d’exemple et passer `--players 2` uniquement pour un groupe initial de deux joueurs.

```powershell
python -B -m tools.lan_bridge.connected_pc --confirm-connected-kino --guest 192.168.1.42 --players 1
```

#### Lire le bilan

Le fixe demande une fiche à son propre jeu sur UDP 28960. Il vérifie le retour en ligne de l’hôte, la carte, le mode, le nombre de places, le processus et la route. Il envoie la fiche intacte depuis 28965 au navigateur du portable sur 28964, puis répond une fois à sa demande exacte `getinfo xxx` dans les 90 s suivant la réception de la fiche. L’option `--reply-only` omet l’envoi initial si le navigateur connaît déjà cette adresse. La socket de découverte se ferme après la réponse. Les deux jeux gèrent la session directement.

| Résultat sur le fixe | Ce qu’on peut en déduire |
| --- | --- |
| Pas de champ `trial` ou mesure interrompue | Vérifier les réglages, la fiche native, le nombre initial et la stabilité du salon. |
| `no_fresh_search` ou `traffic_limit` | Aucune actualisation vérifiée. Ne pas sélectionner une entrée en cache. |
| `no_join_marker` | Aucune demande d’entrée reconnue dans le journal après la réponse. Vérifier le résultat du portable. |
| `request_observed` ou `host_rejected` | Le journal mentionne une demande ou un refus. Consulter les catégories de `markers`. |
| `count_only`, `admission_unconfirmed` ou `ambiguous` | La chronologie ou le compteur ne suffit pas pour attribuer une admission à l’essai. |
| `host_admission_observed` | Le fixe a enregistré une demande pour un joueur, une admission, puis un compteur augmenté d’une place et son rôle d’hôte. Vérifier le même groupe sur chaque écran. |

Le compteur peut manquer si le journal n’a pas été relu à temps. Un succès sur PC ne prouve aucune compatibilité PlayStation. En cas d’échec, utiliser `Kino-Portable.cmd --report` sur l’invité. Une entrée filtrée, une incompatibilité de mod ou une expiration avant la demande de place sont des résultats distincts. Le portable charge `mods/t5zr_party` et le fixe garde le menu standard. Ce facteur reste à contrôler. Partager uniquement les catégories, les versions et les compteurs anonymes.

#### Décoder la découverte sans lancer BO1

```powershell
python -B -m tools.lan_bridge.party_codec --demo
python -B -m unittest discover -s tests/lan_bridge -p "test_connected_pc.py" -v
```

La démo vérifie une recherche PS5 publique de 20 octets, puis produit la demande PC `2getinfo xxx` de 16 octets. L’aperçu inverse utilise une fiche fictive de Kino. En jeu, `pc_discovery` décrit la demande et la réponse natives. Pour une annonce PlayStation envoyée par `connected_party`, `ps5_discovery` décrit la recherche acceptée et la réponse 3145. Les messages inconnus restent opaques. Le décodeur public n’affiche ni nom, ni adresse, ni valeur d’invitation. Il ne traduit pas la négociation de session.

**English.** Start a connected private Kino party at 1/4 on the host. Open the LAN browser on the guest with F9 then F5. Run `Kino-PC.cmd` on the host. Follow the prompts and refresh once with R when the browser is requested. Only confirm with C then Y if the host answered and a single expected lobby is listed. Read back `party_playerCount;party_host` after the attempt and compare both screens. A 2/4 starting party requires a third PC. Use a trusted private /24 only. The native listing contains session data. No console admission has been verified.

### T5ZR-Amis

**Continuité du salon, r5417.** Après le refus de la Play, le portable a quitté le groupe et le fixe lui a envoyé une nouvelle invitation Amis sans quitter Kino. Le portable a rejoint à nouveau. Les deux écrans affichaient 2/4. Le journal de l’hôte a confirmé successivement l’envoi, la demande de place et l’admission. L’analyse REA et Ghidra du client PC distingue la création de session de la mise à jour normale du groupe. Les lignes `Session modify complete` seules ne signalent aucune recréation.

Deux recherches natives séparées par un retour en ligne ont donné `listing_reference = unchanged`. Les deux références LAN étaient identiques et non nulles. L’hôte a confirmé 2/4 en mode connecté après chaque bascule. On ne sait pas si cette référence LAN est celle que le jeu en ligne accepte. Aucune valeur d’invitation ne figure dans le bilan.

**Lobby continuity, r5417.** The laptop left and rejoined through a fresh Friends invitation after the PS5 rejection. Both PCs showed 2/4. The host logged an invitation, a slot request and an admission. Two native LAN replies separated by a return to online mode carried the same nonzero reference. Neither observation establishes that the online host accepts the LAN reference or that a PlayStation can join.

**Comparaison de format.** Le Debian a rediffusé une seule recherche valide de la Play sur le LAN. Le salon Kino PS5 à 1/4 a répondu en 109 ms, avec une fiche de 267 octets et un contrôle de somme valide. La fiche de la passerelle à 2/4 fait 261 octets. Retirer les longueurs du nom d’hôte et de `hw` ramène chaque taille à 251 octets. Le même ordre des champs, le même format de référence et d’adresse et la même largeur du champ d’invitation ne prouvent pas que les deux jeux en interprètent le contenu de la même façon.

**Discovery format.** A single rebroadcast of a fresh console search elicited a 267-byte 1/4 reply in 109 ms. The translated 2/4 reply measured 261 bytes. Both measured 251 bytes excluding the hostname and `hw` values. Field order, reference and address syntax, and invitation field width matched. This check compares structure only.

**Essai direct à 2/4.** Après le retour en ligne de l’hôte, la passerelle a envoyé une seule annonce 3145 à la PS5. Elle utilisait la fiche native du groupe Amis et indiquait le port UDP 3074 du jeu sur le fixe. La Play a vu le salon, puis a affiché « La session de jeu n’est plus disponible ». Le journal du fixe a confirmé 2/4, `party_host 1`, `onlinegame 1`, `systemlink 0` et `com_useRawUDP 0`. La passerelle s’est arrêtée dès l’envoi. Le motif du refus en direct reste inconnu.

**Direct trial at 2/4.** Once the host was back online, the bridge translated a fresh Friends listing into a single 3145 reply advertising the PC game's own UDP port 3074. The PS5 saw the lobby and reported that the session was unavailable. The host still reported 2/4. The bridge exited after discovery, so this trial cannot confirm the rejection code observed through the relay.

**Essai PS5 du 26 décembre 2026.** La PS5 a affiché le salon, puis « La session de jeu n’est plus disponible » après une sélection. Le fixe a confirmé deux joueurs sur quatre avant et après l’essai. Aucune manche lancée.

| Mesure sur le fixe en r5417 | Résultat |
| --- | --- |
| Relais local vers UDP 3074 | 7 envois, 7 arrivées, 7 lectures attribuées au jeu et aucun rejet observé par Windows |
| Premier échange | 16 octets vers le jeu, 38 octets en retour |
| Suite de l’échange | 6 demandes de 189 octets et 6 réponses de 15 octets. Le relais classe l’échange `bad_security_id`. Aucun retour sur un autre port pendant les 15 secondes. |
| Journal de BO1 | Aucune nouvelle ligne pendant la mesure. Le motif du refus vient du relais. |

Ce résultat écarte l’hypothèse d’une absence de lecture sur 3074 pour cet essai. La présence des trois champs dans la fiche native ne prouve ni leur validité après le retour en ligne ni leur compatibilité avec la console. Aucune erreur de version n’a été observée à cette étape.

**PS5 trial, 26 December 2026.** The console found the lobby but could not join. Windows attributed all seven reads to the game on the monitored route. The relay saw a 38-byte response to the first 16-byte request, followed by six 189-byte requests and six 15-byte responses. It classified the exchange as `bad_security_id`. There were no replies from another port and no new game log lines during the 15-second window. The host still reported 2/4. The cause of the rejection remains unknown.

**Résultat sur le fixe en r5417.** L’hôte a invité le portable via Amis et les deux joueurs sont restés dans le même groupe avant la manche. Avec le transport UDP brut seul, le journal de diagnostic a confirmé la réception locale de `2getinfo`. Aucune fiche n’est revenue en deux secondes. L’analyse REA et Ghidra du gestionnaire PC montre deux conditions préalables à la réponse, `onlinegame 0` et `systemlink 1`. Le jeu vérifie aussi le rôle d’hôte et l’état de la partie. Le code étudié distingue le menu `frontend` d’une carte déjà lancée.

| État du groupe à 2/4 | Résultat sur UDP 28960 |
| --- | --- |
| En ligne, réglages d’origine | Aucune fiche reconnue |
| En ligne, `com_useRawUDP 1` temporaire | Demande vue par le gestionnaire, aucune fiche reconnue |
| Brève sélection LAN, même groupe, transport brut | Trois réponses natives 3141 en trois contrôles. Kino, Zombies, 2/4 et trois champs de session renseignés |

Le jeu a diffusé la réponse via une autre interface locale. Dans le champ de routage de 25 octets, le premier emplacement désigne le fixe sur 3074, les deux suivants sont libres et le dernier diffère de la boucle locale du profil isolé. Le traducteur conserve les champs d’invitation opaques et remplace le nom par `T5ZR-Amis`. La route traduite indique uniquement l’adresse privée du fixe avec le port du relais ou celui du jeu selon le mode. La vérification locale a produit 261 octets et confirmé le retour de l’hôte en ligne à 2/4. Le jeu peut diffuser sa fiche native sur son réseau, y compris lors du contrôle local. Utiliser uniquement un LAN privé de confiance.

1. Utiliser le client connecté sans mod de menu, en partie privée sur Kino à 2/4. Vérifier `onlinegame 1`, `systemlink 0`, `com_useRawUDP 0`, `party_host 1` et `showpackets 0`. Relever `logfile`, puis saisir `logfile 2` et `shortversion`. Ne lancer aucune carte.
2. À la racine du projet, choisir une seule des commandes PowerShell ci-dessous. La première vérifie la traduction. La deuxième compare deux fiches du même groupe en mémoire. Les deux dernières répondent à la Play et exigent son IPv4 vérifiée sur le même réseau privé /24. Seul le mode avec relais `--console` accepte le compteur facultatif `--witness`.

```powershell
python -B -m tools.lan_bridge.connected_party --confirm-connected-kino --check-only
python -B -m tools.lan_bridge.connected_party --confirm-connected-kino --compare-windows
python -B -m tools.lan_bridge.connected_party --confirm-connected-kino --console $IP_PS5
python -B -m tools.lan_bridge.connected_party --confirm-connected-kino --direct-console $IP_PS5
```

3. Au premier signal d’attente des réglages, saisir la ligne suivante en une fois dans la console du jeu. Elle revient aux valeurs initiales après `wait 45`. Une bascule peut interrompre le groupe. Si le jeu refuse une commande, vérifier les valeurs et rétablir les réglages de l’étape 1 avant de continuer.

```text
onlinegame 0;systemlink 1;com_useRawUDP 1;onlinegame;systemlink;com_useRawUDP;wait 45;onlinegame 1;systemlink 0;com_useRawUDP 0;com_useRawUDP;onlinegame;systemlink;party_playerCount;party_host
```

   Avec `--compare-windows`, rester dans le même groupe à 2/4 avec `logfile 2`. Après le retour en ligne, attendre le second signal **PRÊT** et saisir la même ligne une seconde fois. Pour ce mode et `--check-only`, rétablir la valeur initiale de `logfile` dès la fin du contrôle et s’arrêter ici. Ces deux modes n’envoient rien à la Play.

4. Le mode `--witness` attend la commande `BO1-Invite.exe --console-relay` avec le port indiqué dans un terminal administrateur. Utiliser le compteur recompilé depuis ce paquet. Le témoin suit uniquement les événements de la source réservée vers le port 3074 et s’arrête au plus tard après 90 secondes. Les lectures sans adresse sur le même socket peuvent inclure du trafic du portable. Comparer les lectures attribuées à la source.
5. Attendre **PRÊT · T5ZR-Amis** avant d’ouvrir la recherche LAN sur la Play. Une seule recherche valide déclenche une réponse directe. Sélectionner une fois le salon à 2/4 sans actualiser. Avec `--direct-console`, la passerelle s’arrête dès l’envoi de la fiche. Avec `--console`, elle relaie les datagrammes de session intacts pendant 15 secondes maximum. Vérifier le nombre de joueurs sur les trois écrans, puis rétablir la valeur initiale de `logfile`. Aucun passage à 3/4 n’est confirmé.

Avant l’annonce, la passerelle vérifie le retour en ligne et refuse un changement du groupe détecté dans le journal. Après l’annonce, le relais accepte un passage de deux à trois joueurs. Le champ `post_listing_count` indique le dernier compteur relu depuis l’envoi, ou `null` en l’absence de lecture. Ce compteur ne permet pas d’identifier le nouvel arrivant.

Le champ `session_read` du témoin compare les envois du relais aux lectures de 16 octets attribuées au processus du jeu. Le champ `exchange.stage` indique séparément ce que le relais a reçu en retour. Aucun de ces compteurs ne prouve à lui seul l’entrée dans le salon.

| `session_read` | Interprétation | Interpretation |
| --- | --- | --- |
| `no_16b_request_forwarded` | Le relais n’a transmis aucune demande de 16 octets. Vérifier la découverte et la confirmation d’adresse. | No 16-byte request forwarded. Check discovery and address confirmation. |
| `inconclusive_counters` | Les compteurs sont incomplets ou contradictoires. | Counters are incomplete or inconsistent. |
| `no_attributed_16b_read` | Windows a signalé la réception, sans lecture de cette taille attribuée au jeu pour cette source. | Windows indicated receipt. No read of that size was attributed to the game for this source. |
| `16b_read_without_observed_reply` | Le jeu a lu au moins une demande. Le relais n’a observé aucune réponse pendant la mesure. | The game read at least one request. The relay saw no reply during the observation window. |
| `16b_read_observed` | Au moins une lecture confirmée. Consulter `exchange.stage` pour la suite. | At least one read confirmed. Check `exchange.stage` for the next step. |

Pour contribuer, publier uniquement la version du client, le mode de test, les compteurs anonymes, le résultat affiché et les modifications reproductibles. Ne joindre aucun journal brut, nom de joueur, identifiant, adresse, clé ni paquet.

**English.** The connected private group stayed at 2/4. The raw UDP toggle alone allowed the local party query to reach the game without a recognized reply. The PC handler checks both `onlinegame 0` and `systemlink 1` before answering. With these settings briefly active, three probes returned three native Kino listings. The local translation produced a 261-byte protocol 3145 listing. All three original transport and menu settings were restored and the host still had two players. Admission from a PlayStation remains unverified.

Use a trusted private /24 network. The game itself can broadcast the native listing even in check-only mode. Start at the connected 2/4 lobby with the values in step 1. Note the original logging value and enable immediate logging before starting the tool. Run one command from step 2, then enter the single in-game line in step 3 when prompted. For `--compare-windows`, repeat the line at the second prompt in the same lobby. Both local checks end here. Restore logging after the check.

For either console mode, wait for **PRÊT · T5ZR-Amis** before one console search and one selection. The bridge sends one unicast reply to the selected device and excludes the original hostname and fourth endpoint. With `--direct-console` it exits immediately. With `--console` it forwards unmodified session datagrams for at most 15 seconds. Only the latter supports `--witness` with the rebuilt Windows observer. The relay allows a rise to three players after publication. A null `post_listing_count` means no new count was logged. Check all three screens and restore logging. Share only anonymized counters, versions, outcomes and reproducible changes.

### Choix de l’hôte

Pour garder **Amis**, utiliser le client T5 connecté et la passerelle sur le même PC. Plutonium permet d’[inviter depuis le salon Zombies](https://plutonium.pw/docs/custom-games/#t5). Son [mode LAN](https://plutonium.pw/docs/game-features/command-line/lan/) désactive les services du compte. Le menu standard reste chargé. Le panneau indépendant ne modifie ni le client ni les fichiers des invités.

Le Debian peut aussi héberger le relais court du salon connecté. La recherche mesurée vise directement l’adresse de [diffusion IPv4](https://www.rfc-editor.org/rfc/rfc919.html) du sous-réseau. Modifier le DNS de la console ne redirige pas ces datagrammes. Le dédié et le client privé ont donné des réponses différentes, leurs résultats sont à séparer.

## Reproduire le test de découverte

Utiliser PowerShell 7 sur le PC avec Python 3.10 ou plus récent. Remplacer l'adresse d'exemple par l'adresse et le préfixe réels de la PS5. Les nouvelles commandes exigent un sous-réseau privé entre /24 et /30. Elles diffusent sur ce sous-réseau trois annonces publiques au maximum par essai, après une recherche de cette console.

### Salon privé avant la manche

Sur le PC, ouvrir Plutonium en mode connecté, puis **Zombies → En ligne → Partie privée**. Choisir Kino, garder le groupe ouvert et rester au salon. Pour le premier contrôle, rester seul à 1/4. Pour le contrôle avec un ami, l’inviter via **Amis** puis vérifier sa présence avant de confirmer l’occupation. Garder les joueurs et la carte inchangés pendant chaque mesure.

1. Sur PS5, rester hors de la liste LAN. Ouvrir [LAN-Amis.cmd](../LAN-Amis.cmd) sur le PC. Renseigner l’IPv4 actuelle de la console avec son préfixe et sélectionner le nombre de joueurs **actuellement visibles**, hôte compris. À 4/4, il n’y a plus de place. Le panneau ne déduit jamais l’occupation de la sauvegarde.
2. Garder **Diagnostic · Relais via l’IPv4 du PC** et cliquer sur **Confirmer le salon et lancer l’essai**. Le signal arrive après les vérifications et l’ouverture des ports. On peut aussi lancer le même contrôle depuis PowerShell. Remplacer `-Players 1` par `-Players 2` ou `-Players 3` si nécessaire.

   ```powershell
   & .\tools\Test-T5ZRPrivateKino.ps1 -Check
   & .\tools\Test-T5ZRPrivateKino.ps1 -ConfirmedKinoLobby -PS5 192.168.10.2/24 -Players 1 -RelaySession -Headers -LocalInterface
   ```

3. Au signal, sur le PC, ouvrir la console avec **²**, saisir uniquement `shortversion`, valider puis refermer la console. Cette lecture facultative sert à vérifier si une réponse de la console est aussi écrite dans le journal. Ne modifier aucun réglage.
4. Sur PS5, ouvrir la liste LAN et choisir `T5ZR-private` avec X dès son apparition. Si la liste est vide, attendre trois secondes avant d’actualiser. Après 90 secondes sans recherche ou 40 secondes après la première recherche, l’essai s’arrête. Le relais transmet les datagrammes de session intacts pendant 15 secondes au plus, dans la limite de 12 messages par sens. **Ne pas lancer une partie avec ce relais temporaire.**
5. Vérifier les deux écrans. Chercher un joueur supplémentaire dans le même salon, par exemple 2/4 si le PC était seul, 3/4 si son ami était déjà présent. Quitter la liste avant de changer de mode et attendre une nouvelle annonce. Le bouton **Arrêter** ferme le diagnostic en cours sans fermer T5.

| Variante | Options après le nombre de joueurs | Ce qu’on peut vérifier |
|---|---|---|
| Relais via l’IPv4 du PC | `-RelaySession -Headers -LocalInterface` | Le même port temporaire lié à l’IPv4 privée du PC sert aux deux sens. La destination du jeu est cette même IPv4 sur UDP 3074. |
| Relais prolongé | `-RelaySession -Headers -LocalInterface -ExtendedTrial` | Laisser le temps de vérifier une entrée dans le groupe et un éventuel chargement. |
| Relais via la boucle locale | `-RelaySession -Headers` | Reproduire le trajet précédent vers `127.0.0.1:3074` avec une deuxième socket. |
| Direct, annonce 3145 | `-Direct` | Sélectionner `T5ZR-direct`. Après la découverte, les jeux communiquent directement. La fermeture de l’outil ne coupe pas ce trajet. |
| Direct, annonce 3141 | `-Direct -NativeVersion` | Vérifier seulement la visibilité de `T5ZR-direct` en conservant la version du PC et la somme de contrôle correcte. |

Le client PC reste en 3141 dans les cinq cas. Les essais directs attendent 45 secondes avant la première recherche puis 40 secondes. Le lanceur contrôle le profil standard, les ports du client, l’IPv4 locale et le préfixe. L’annonce contient l’adresse privée du PC. Elle reste visible sur le LAN. La passerelle ne crée ni identité ni données d’authentification.

**Essai prolongé facultatif.** Si le PC reste à 1/4 et si le même échange se répète, prolonger le relais ne résout pas le blocage. Si l’échange progresse, refaire une recherche en mode prolongé. Le premier aller-retour doit réussir dans la fenêtre initiale. Ensuite le relais reste ouvert cinq minutes au maximum à partir de la première demande, avec arrêt après 15 secondes de silence dans un sens. Le bouton **Arrêter**, la fermeture du panneau et la fin du délai coupent le relais. Les deux jeux doivent montrer les mêmes joueurs avant tout essai de chargement. **Une nouvelle partie peut remplacer la sauvegarde de l’hôte.**

Le relais accepte uniquement les deux adresses et ports prévus. Il limite les datagrammes à 1 400 octets et écarte les commandes hors session. L’essai prolongé s’arrête au-delà de 250 transmissions par seconde, les deux sens confondus. Il ne détaille que le début de l’échange, jusqu’au douzième message dans un sens, puis affiche seulement les totaux dans la sortie JSON. Il ne traduit pas le trafic de jeu.

### Ce qu’indiquent les contrôles du salon privé

Avec le relais et `-Headers`, le panneau sépare les lignes écrites **avant la demande de session** (`before_session`) et les lignes écrites **à partir de cette demande** (`client_log`). La séparation intervient juste avant la tentative de transfert au PC. Elle concerne les écritures sur disque, qui peuvent arriver en retard. Une ligne à cheval sur la limite est écartée. En mode direct, le relais ne voit pas la sélection et les indices couvrent toute la fenêtre. La [révision du client](https://plutonium.pw/docs/changelog/#r5140) reste locale. Le témoin `console_response` indique seulement que le format de réponse à `shortversion` a été reconnu. Il ne garantit pas la journalisation des messages de groupe.

| Indice pendant le test | Vérification suivante |
|---|---|
| `no_writes` ou aucun indice reconnu | Faire le même relevé avec un ami PC qui accepte une invitation. Un journal silencieux ne permet pas de trancher. |
| `direct_received` ou `direct_reply` | Le jeu signale une demande directe ou une réponse. Vérifier séparément si le groupe signale une arrivée. |
| `mod_info_requested` ou `mod_info_received` | L’hôte a reçu une demande d’informations sur le mod ou le client en a reçu la réponse. Ces messages ne confirment ni un téléchargement ni une entrée dans le groupe. |
| `mod_mismatch` | Le jeu a écrit `fs_game mismatch`. Comparer les profils chargés sur les deux PC. |
| `already_running` | Le jeu signale un refus de rejoindre une partie en cours. Vérifier si une carte a réellement chargé et si le groupe a reçu `joinParty`. Cette erreur apparaît aussi au menu. |
| `join_received` | Le journal mentionne une demande de groupe. Chercher ensuite une acceptation, un refus ou un renvoi vers un serveur. |
| `session_id_unregistered`, `session_id_rejected` ou `session_reset_received` | Le journal signale un identifiant non enregistré, un rejet ou une réinitialisation. Vérifier si cela se produit aussi sans sélection PS5. Aucun identifiant ne figure dans le bilan. |
| `no_public_slot` | Relever la confidentialité du groupe dans le menu. Le nombre de places libres à l’écran ne dit pas qui peut entrer. Le panneau ne change aucun réglage. |
| `wrong_netcode` | Comparer avec une invitation PC sur la même version. Le numéro 3145 de l’annonce ne change pas le protocole du jeu. |
| `server_redirect` | Le journal mentionne un renvoi vers un serveur. Vérifier si le joueur arrive réellement. |
| `member_accepted` ou `joined_lobby` | Comparer les membres et les compteurs des deux côtés avant de tenter le chargement. |

**Visibilité du salon.** Sur BO1 affichant 73.7.2 sur PS5 et T5 Co-Op r5369 sur PC, les annonces directes avec contrôle d’erreurs valide ont donné, dans l’ordre, un salon visible en 3145, une liste vide en 3141 et un salon visible au retour en 3145. Seuls le champ de protocole et la somme de contrôle variaient. Garder 3145 pour tester la découverte. L’hôte reste en 3141 et les deux tentatives d’entrée ont échoué.

**Après la sélection.** Sur le salon connecté, le relais a transmis une demande de 16 octets puis une réponse de 38, suivies de six échanges de 189 et 15 octets. Lors de l’essai avec lecture du statut, les six réponses de 15 octets indiquaient `bad_security_id`. La réponse indique un refus de l’identifiant de session pendant la négociation. Elle ne permet pas de trancher entre une donnée manquante, périmée ou inconnue de l’hôte. L’hôte est resté à 1/4. Les essais directs précédents ne contiennent aucune observation de ce statut.

Le panneau lit cette catégorie uniquement pour les réponses du PC au format attendu. Un autre code donne `unknown`. Le rapport ne conserve aucune valeur d’identification. Les marqueurs du journal sont indépendants. En particulier, `session_reset_received` signifie que le PC a **reçu** un message, alors que le statut du relais indique que le PC en a **envoyé** un. Le diagnostic de paquet invalide issu de QoS concerne une autre fonction.

### Essais avec deux PC déjà réunis sur Kino

L’invitation entre les deux clients Plutonium r5369 a abouti avant les essais PS5. Le fixe a enregistré `member_accepted` et les deux joueurs voyaient le même salon à 2/4. Le contrôle `SessionAddressMatches` a confirmé le choix de l’interface LAN sur le fixe avant et après les essais. L’hôte est resté en protocole 3141. Le nombre de joueurs de la fiche de découverte a été renseigné à partir du compteur à l’écran.

| Trajet et protocole annoncé | Recherches reçues | Annonces envoyées | Résultat sur la PS5 |
|---|---:|---:|---|
| Relais du fixe, 3145 | 4 | 1 | Salon visible, session indisponible après sélection |
| Direct, 3145 | 4 | 1 | Salon visible, même erreur à l’écran |
| Direct, 3141 | 8 | 3 | Liste vide, aucune tentative d’entrée |

Le relais a reçu une demande de confirmation d’adresse et y a répondu. Après un premier échange de 16 puis 38 octets, le fixe a répondu `bad_security_id` aux six demandes suivantes. Le trajet direct ne permet pas de lire le motif du refus. Le journal du fixe n’a écrit aucune nouvelle ligne pendant ces trois fenêtres. Le code de refus provient uniquement des réponses observées par le relais.

Le groupe est resté à 2/4. Le choix de la bonne interface et la présence d’un invité PC accepté n’ont pas suffi pour faire entrer la PS5. La fiche de diagnostic ne fournit pas de référence de session commune. Ces essais ne déterminent pas si une session compatible peut être publiée par les deux clients. Aucune manche n’a été lancée.

### Vérifier si le jeu publie sa propre fiche

L’annonce `T5ZR-direct` reste une fiche construite par la passerelle, même avec `-NativeVersion`. Les contrôles ci-dessous observent les diffusions sur un Debian du même LAN. Arrêter les relais et annonces de test avant de commencer. Les deux modes laissent les jeux ouverts et ne publient aucun salon.

**Installation de la V4 sur Debian.** Depuis la racine du projet, remplacer `pont-lan` par un alias SSH existant et vérifié. Utiliser un compte ordinaire avec Python 3.10 ou plus récent. Le lanceur actuel utilise le dossier V4, qui peut coexister avec les versions précédentes. Ne pas répéter cette étape si la V4 est déjà installée.

```powershell
$modules = 'analyze','compat','discovery','framed','kino','lobby','party_events','private_lobby','relay','route_preview','publication'
$files = $modules | ForEach-Object { ".\tools\lan_bridge\$_.py" }
ssh.exe -T -o StrictHostKeyChecking=yes pont-lan 'mkdir -m 700 t5zr-publication-v4'
if ($LASTEXITCODE) { throw 'Dossier non créé.' }
scp.exe -o StrictHostKeyChecking=yes @files pont-lan:t5zr-publication-v4/
if ($LASTEXITCODE) { throw 'Copie incomplète.' }
```

**Observer la création du salon et le passage de 1/4 à 2/4.** La première mesure à 2/4 a commencé après l’arrivée de l’invité. Pour repérer une émission au moment de la création ou de l’invitation, commencer avec les deux PC au menu Zombies en mode connecté et la Play hors LAN. Sur le PC hôte, remplacer le réseau d’exemple et l’alias SSH. Si nécessaire, ajouter `-SshConfig exemple.conf` pour un fichier dans le dossier utilisateur `.ssh`.

```powershell
& .\tools\Test-T5ZRPrivateKino.ps1 -ObserveFormation -PS5 192.168.10.2/24 -DebianHost pont-lan
```

1. Attendre le signal de disponibilité du Debian et du lecteur local du journal. Créer une partie privée Kino sur le fixe. Inviter le deuxième PC via **Amis** puis accepter dessus. Ne pas lancer la manche.
2. Une fois les deux écrans à **2/4**, ouvrir **Zombies → LAN → Rejoindre** sur la Play. La première recherche doit arriver dans les trois minutes suivant le signal. Actualiser deux fois à trois secondes d’intervalle et observer dix secondes sans sélectionner de salon. Si les deux PC ne sont pas prêts, laisser expirer le contrôle.
3. Noter si une fiche apparaît spontanément. Le mode est passif. Il n’envoie aucune demande au jeu et ne tente aucune connexion. La valeur de `clients` au premier niveau du bilan est la cible de l’essai. Seul le champ `clients` dans une fiche indique l’occupation annoncée.

Le journal reste sur le PC. `pc_control.current_window.invitation = accepted` indique que les nouvelles lignes complètes contiennent, dans l’ordre, l’envoi, la demande d’une place et l’acceptation. Le contrôle repart de zéro quand le salon ferme ou change. L’écriture différée peut décaler les lignes ou les rendre indisponibles. Un ancien `invite_before = accepted` ne valide pas la nouvelle invitation.

**Observer un salon déjà ouvert.** Utiliser cette variante pour conserver le salon actuel à 2/4. Sur la Play, revenir au menu Zombies hors LAN.

```powershell
& .\tools\Test-T5ZRPrivateKino.ps1 -ObservePublication -ConfirmedKinoLobby -Players 2 -PS5 192.168.10.2/24 -DebianHost pont-lan -QueryHost
```

Au signal, ouvrir la liste sur PS5 dans les 90 secondes, actualiser deux fois à trois secondes d’intervalle puis attendre dix secondes. Relever si un salon apparaît sans le sélectionner. Ne pas lancer de manche.

Retirer `-QueryHost` pour une écoute entièrement passive. Avec cette option, une fois l’écoute fermée et les ports du fixe revérifiés, le Debian adresse une seule demande publique `getinfo xxx` au port de jeu 28960 du PC qui a ouvert la session SSH. La réponse reste séparée des diffusions. Cette option est incompatible avec `-ObserveFormation`.

**Lecture du bilan des deux modes.** Le Debian écoute les diffusions dirigées du sous-réseau et la diffusion limitée IPv4 sur UDP 17476 et 28960. Seules les adresses prévues du fixe et de la Play sont classées. La fenêtre se termine dix secondes après la dernière recherche valable, au plus tard 25 secondes après la première, ou au bout de 512 datagrammes. Aucun envoi vers la PS5, aucun relais de session et aucun enregistrement des paquets. Le bilan ne contient ni nom, ni adresse, ni valeur de session.

| Indice | Interprétation |
|---|---|
| `pc_control` | Vérifie la carte de session et la succession des événements du journal avant et après l’essai. `accepted` indique l’envoi, la demande puis l’acceptation d’un joueur dans cet ordre. Confirmer l’occupation à l’écran, car les lignes ne prouvent ni l’identité ni la présence actuelle du joueur. |
| `broadcast.status = kino_reply_observed` | Une fiche Kino de l’adresse du fixe a suivi une recherche sous deux secondes. L’adresse et le délai ne prouvent pas quel programme l’a émise. Comparer le protocole, l’occupation et la présence des champs avec la référence PlayStation. |
| `broadcast.outside_search` | Jusqu’à huit descriptions anonymes de fiches émises avant la première recherche, hors délai, sur le canal PC ou depuis un port source inattendu. Une fiche à 1/4 avant la recherche ne contredit pas une réponse à 2/4. |
| `broadcast.paths` | Nombre de recherches et de fiches par destination. `limited` désigne la diffusion limitée et `subnet` celle du sous-réseau. Seules les fiches à destination du port 17476 peuvent être rapprochées de la recherche PS5. |
| `broadcast.latest_reference_shape` | Une réponse observée après la dernière recherche présente le format 3145, l’occupation attendue et tous les champs de référence sans contradiction entre les réponses. Leur contenu et leur validité restent inconnus. Une réponse antérieure seule ne suffit pas. |
| `no_host_broadcast_observed` | Une recherche valide a été reçue et aucune diffusion du fixe n’a été observée sur cette destination. Une réponse directe à la Play peut échapper au Debian. |
| `diagnostic_present`, `mixed_replies`, `incomplete`, `traffic_limit`, `no_valid_search` | Contrôle ambigu ou incomplet. Vérifier les relais, l’adresse de la console et le moment de la recherche. |
| `no_matching_listing` | Trafic du fixe observé sans fiche Kino associée. Examiner les compteurs avant de conclure. |
| `host_query` | Résultat indépendant de la demande facultative, même si aucune recherche valide n’a été reçue. Cette demande est omise en cas de fiche de diagnostic, de fenêtre tronquée ou de trafic excessif. Un délai dépassé ne prouve pas l’absence du salon. |

Une fiche complète indique seulement que les champs attendus sont présents. L’outil ne les réutilise pas. Le passage à 3/4 sur les trois écrans reste le critère d’entrée, à tester séparément.

**Résultat en jeu à 2/4.** La première fenêtre n’a reçu aucune recherche valide. Après sa fermeture, la demande publique du Debian au port de jeu 28960 du fixe est restée sans réponse pendant deux secondes. La seconde fenêtre, entièrement passive, a compté huit recherches valides de la PS5 et aucune diffusion du fixe vers UDP 17476. La liste de la Play est restée vide. Les deux contrôles du fixe ont retrouvé l’invitation acceptée et la bonne interface avant et après chaque fenêtre.

Après l’essai, T5 écoutait sur UDP 28960 et 3074. Aucune écoute UDP IPv4 sur 17476 n’était ouverte sur le fixe lors de cette vérification. Il s’agit d’un relevé ponctuel. Le Debian ne pouvait pas voir une éventuelle réponse directe du fixe à la console. L’essai portait uniquement sur la découverte, sans sélection de salon ni tentative d’entrée.

#### Observations avec la V2

| Fenêtre | Observation | Limite |
|---|---|---|
| Deux PC à 2/4, Play en recherche | Huit recherches sur la diffusion du sous-réseau vers UDP 17476. Aucune diffusion du fixe observée sur 17476 ou 28960. Liste vide sur la Play. | Le journal n’a reçu aucune écriture. L’acceptation lue avant et après pouvait provenir d’un salon précédent. |
| Création du salon avec écriture immédiate du journal | Le journal a confirmé la création puis l’envoi de l’invitation. Les 171 relevés IPv4 du processus T5 sur le fixe montraient les ports UDP 3074 et 28960, aucun ne montrait 17476. Le salon a ensuite affiché 2/4. | La fenêtre s’est terminée avant de constater l’acceptation dans le journal. Aucune recherche PS5 n’a été observée pendant cette fenêtre. Une ouverture très courte entre deux relevés reste possible. |

Ces observations ne constituent pas une séquence complète de création, acceptation puis recherche. Les sondages de ports concernent le processus T5, pas le relais. La V2 passive n’a jamais envoyé de fiche de substitution. Une liste vide pendant cette écoute n’est donc pas un nouvel échec de négociation. Aucune tentative d’entrée PS5 n’a été mesurée.

**Inviter depuis le fixe.** Depuis **En ligne**, ouvrir d’abord **Partie privée** et attendre l’affichage du salon Kino avant d’ouvrir **Amis**. Pendant cette session, le portable apparaissait en ligne dans les deux menus, mais l’invitation n’était proposée que depuis le salon. L’[action PC du menu](https://github.com/plutoniummod/client-raw-assets/blob/978a998eafb57872a9e8dc8a1558879b8c637a9f/t5/ui/xboxlive.menu#L245-L255) demande la création du groupe. Le [salon privé](https://github.com/plutoniummod/client-raw-assets/blob/978a998eafb57872a9e8dc8a1558879b8c637a9f/t5/ui/xboxlive_privatelobby.menu#L109-L133) configure ensuite les paramètres de la partie. Ces actions ne documentent pas de publication de session PlayStation.

### V4 · Le client T5 connaît-il le port de diffusion ?

**Résultat de l’analyse statique.** Les deux exécutables BO1 examinés contiennent le nom `net_port`. Aucun des deux ne contient le texte `net_broadcast_port`. Dans le lanceur commun, la seule référence directe trouvée à ce dernier nom figure parmi 3 331 entrées consécutives d’une table de noms. Les noms voisins incluent des réglages de ligue présents dans le [guide BO2](https://gmzorz.com/bo2dvars). Les [relevés historiques de BO1](https://wiki.zeroy.com/index.php/Call_of_Duty_7:_Dvars_List) recensent `net_port` et omettent `net_broadcast_port`. Le partage du lanceur entre plusieurs jeux et la possibilité d’un accès indirect empêchent de conclure sur l’enregistrement de cette variable dans T5 Co-Op.

La comparaison des huit exécutables de jeu livrés avec Plutonium a précisé cette piste. Seuls `t6mp.exe` et `t6zm.exe` contiennent ce nom en ASCII ou UTF-16LE. Dans T6 Zombies, `net_port` et `net_broadcast_port` ont deux appels d’enregistrement voisins. Sur T5, la présence du nom dans le lanceur commun reste le seul indice positif. La lecture en jeu suffit pour décider si le client connecté expose la variable.

**Premier contrôle sur le fixe seul.** Au prochain démarrage habituel, rester au menu Zombies du client connecté, profil standard. Le lanceur vérifie les ports habituels. Aucun salon, compte invité, Debian ou PS5 n’est requis.

```powershell
& .\tools\Test-T5ZRPrivateKino.ps1 -ReadBroadcastPort -Seconds 90
```

Au signal, saisir dans la console du jeu les trois lignes suivantes, séparément et sans leur attribuer de valeur. Si le journal est en écriture différée, activer temporairement `logfile 2` avant les lectures et rétablir ensuite la valeur initiale, habituellement `logfile 1`. Le script ne modifie aucun réglage.

```text
net_port
net_broadcast_port
shortversion
```

Le lecteur se limite aux nouvelles lignes complètes du journal. Les réponses aux deux commandes connues encadrent celle à vérifier. Il ne faut pas employer `set`, qui pourrait créer une variable et fausser la mesure. La [documentation de dvarlist](https://plutonium.pw/docs/game-features/command/dvarlist/) concerne T6 et ce contrôle ne demande aucun inventaire global.

| Résultat de `readback.status` | Sens |
|---|---|
| `unknown_command` | Le client a explicitement rejeté le nom. Écarter cette commande sur cette version et dans ce mode. |
| `integer_domain` | Le client affiche une valeur, un défaut et un domaine entier. `bound_by_t5` vérifie séparément si le processus possède une socket UDP IPv4 sur ce numéro au moment du relevé. Même une socket ouverte ne prouve pas sa fonction. |
| `text_domain`, `unconfirmed_domain`, `invalid_port` | Impossible de confirmer un réglage entier exploitable. Les valeurs sont masquées. |
| `incomplete`, `no_named_reply`, `ambiguous`, `unparsed` | Lecture incomplète, muette ou équivoque. Une absence de réponse ne suffit pas à conclure. |

**Contrôle indépendant du fixe vers le Debian.** Sur World at War, le code relie `localservers` à une fonction qui prépare une demande `getinfo xxx`. Sur BO1, le navigateur peut demander `localservers` quand `ui_netSource` vaut zéro. L’unique référence directe trouvée au nom seul dans `t5sp.exe` correspond au retrait de la commande. L’enregistrement équivalent à celui de World at War reste introuvable. Un chemin du lanceur partagé associe ce nom à une fonction qui retourne immédiatement. Rien ne confirme que ce chemin est celui du client T5 actif.

Garder le PC au menu Zombies, hors salon. Pour que le journal local écrive immédiatement, vérifier `logfile` et passer temporairement à `logfile 2` si nécessaire. Lancer depuis le fixe avec le même alias SSH que pour le contrôle de publication.

```powershell
& .\tools\Test-T5ZRPrivateKino.ps1 -ObservePcSearch -DebianHost pont-lan
```

Au signal, saisir ces trois commandes une à une, sans valeur. La deuxième pourrait diffuser une recherche sur le LAN. Rétablir le réglage de journal habituel à la fin.

```text
ui_netSource
localservers
shortversion
```

Le journal reste sur le PC. Le Debian observe pendant 40 secondes les diffusions UDP du fixe vers 17476 et 28960. Il reconnaît les demandes T5, les autres `getinfo` et `getstatus`, la forme numérotée de 16 octets et la forme encapsulée. Il ignore les fiches et compte séparément les autres diffusions. Aucun argument ou datagramme n’est conservé. Les champs `paths` donnent la destination. Le port local de l’émetteur peut être différent.

| Indice | Décision |
|---|---|
| `pc_control.source` | `zero` correspond à la branche du navigateur identifiée dans T5. `nonzero` indique une autre sélection et `unconfirmed` une lecture absente ou ambiguë. La commande manuelle teste son propre comportement quelle que soit cette sélection. |
| `pc_control.command = unknown_command` | Le journal rejette explicitement la commande. Écarter cette entrée sur ce client. Ne pas attribuer une diffusion simultanée à la commande. |
| `echo_only` | Le journal confirme la saisie avant la réponse à `shortversion`. L’exécution de la fonction reste à établir. |
| `ambiguous` ou `incomplete` | La fenêtre contient plusieurs tentatives ou manque de repères. Éviter de conclure sur le comportement de la commande. |
| `pc_search_observed` | Un trafic de recherche reconnu vient de l’adresse du fixe. Répéter avec un témoin au repos avant d’attribuer l’émission au jeu. |
| `unclassified_pc_broadcast` | Le fixe a émis un autre format, sans recherche reconnue. Consulter les compteurs par destination. |
| `no_pc_search_observed` ou `traffic_limit` | Aucune recherche repérée sur ces deux destinations, ou fenêtre tronquée. Une autre destination ou un envoi direct peut échapper au contrôle. |

Une recherche observée ne prouve ni la publication du salon ni l’admission de la Play. Le contrôle s’arrête à la fermeture de l’entrée SSH. Les essais automatisés utilisent des données synthétiques. La V4 reste à vérifier en jeu.

### Ce que contiennent les menus Zombies

L’examen en mémoire de 192 archives `.ff` de BO1 et 19 de Plutonium T5 a retrouvé les deux actions de `systemlink_flyout` dans `frontend.ff`. L’une vise `menu_systemlink`. L’autre exécute la configuration de jeu, demande `xstartpartyhost` puis vise `menu_systemlink_lobby`. Ces deux derniers noms apparaissent dans des actions ou des conditions. Aucune définition autonome de ces écrans n’a été identifiée dans les chaînes terminées par zéro. Des références indirectes restent possibles.

Le fichier `default_systemlink.cfg` de `code_pre_gfx.ff` change de nombreuses règles et appelle une autre configuration. Aucune activation explicite de la diffusion LAN ou du port n’y a été trouvée. Éviter de le charger sur le profil connecté pour un simple diagnostic. Cinq conditions du menu d’invitation d’origine exigent que `systemlink` soit désactivé. La surcouche Amis de Plutonium a son propre fonctionnement. Conserver le salon connecté comme référence.

Le navigateur de `plutonium_ui.ff` demande les sources 1, 4, 3 et 5 pour les serveurs classés, les amis, les favoris et l’historique. Dans le menu multijoueur de BO1, 0 correspond à la liste non classée. Transposer les commandes du multijoueur à Zombies sur la seule base de ce chiffre serait incertain.

### Distinguer le mode du menu et la création du salon

L’analyse statique de `t5sp.exe` avec Ghidra a retrouvé deux groupes de réglages demandés par l’interface de BO1. Dans l’ordre `systemlink`, `splitscreen`, `onlinegame`, le chemin System Link demande **1, 0, 0** et le chemin en ligne **0, 0, 1**. Le client de test lancé en mode LAN avait gardé `onlinegame` à 1 malgré `systemlink` à 1. La valeur de `splitscreen` manquait. Le titre de la fenêtre et les deux indicateurs de groupe ne suffisent donc pas à identifier le chemin suivi.

Sur cette version de T5, `xstartpartyhost` mène à la création du groupe. Le nom voisin `xstartprivateparty` pointe sur une fonction vide dans le fichier examiné. Le lanceur partagé peut substituer des commandes à l’exécution. Il associe notamment `localservers` à une fonction vide dans un chemin et utilise une fonction différente pour `refreshServers`. Reste à vérifier quel chemin est actif dans T5 Zombies. La recherche de serveurs, la publication d’un salon et l’admission d’un joueur restent trois opérations distinctes.

Pour le prochain essai, partir du menu Zombies sur le fixe, sans mod chargé. Le contrôle utilise uniquement les nouvelles lignes du journal du client sélectionné. Il n’envoie ni demande de jeu ni invitation. Aucun appareil supplémentaire n’est requis.

```powershell
& .\tools\Test-T5ZRPrivateKino.ps1 -ReadFrontend -Seconds 90
```

Au signal, créer le salon Kino depuis le menu, sans lancer la carte. Lire les quatre commandes suivantes dans la console, une par ligne et sans ajouter de valeur.

```text
systemlink
splitscreen
onlinegame
shortversion
```

Pour comparer ensuite le client LAN isolé, relancer le contrôle avec `-LanProfile` suivi du nom du profil de test existant. Pour cette seule lecture, le port de session 3074 ou 3075 doit être confirmé dans le journal et appartenir au même processus que le port de jeu 28964. Les contrôles de relais conservent leurs restrictions. Ne pas forcer les réglages. Si le journal reste en écriture différée, relever la valeur de `logfile` avant un nouvel essai, utiliser temporairement `logfile 2` et rétablir la valeur relevée une fois la lecture terminée.

Sur T5 Co-Op r5369, `splitscreen` affiche « Commande inconnue » et le journal peut omettre cette erreur. Sur le profil isolé, on peut placer les trois lectures `systemlink`, `onlinegame` et `shortversion`, une par ligne, dans `main/zrfront.cfg` puis saisir `exec zrfront.cfg` dans le jeu. Le marqueur du fichier permet au diagnostic de reconnaître cette paire sans attribuer de valeur à `splitscreen`.

| Résultat local | Interprétation |
|---|---|
| `client_log.frontend_mode` | `systemlink` pour 1, 0, 0 · `online` pour 0, 0, 1 · `mixed` pour 1, 0, 1 · `other` pour les autres triplets. Un champ absent signale une lecture non confirmée. |
| Modes partiels | Avec `splitscreen` inconnu, la paire `systemlink`, `onlinegame` donne `lan_split_unknown` pour 1, 0 · `online_split_unknown` pour 0, 1 · `mixed_split_unknown` pour 1, 1 · `idle_split_unknown` pour 0, 0. |
| `lan_config` ou `online_config` dans `markers` | Le journal mentionne le chargement de la configuration correspondante depuis une archive. Ces marqueurs couvrent toute la fenêtre. Leur absence reste indéterminée. |
| `host_start`, `session_create_requested` | BO1 a démarré le groupe ou demandé une session. Seule une entrée réelle dans le groupe confirme l’admission. |

#### Cinq créations sur le PC fixe avec T5 Co-Op r5369

Sur deux profils LAN isolés, `openmenu systemlink_flyout` depuis le menu Zombies a affiché « Rejoindre partie » et « Créer partie ». La sélection de « Créer partie » a chargé `default_systemlink.cfg` puis démarré un groupe sur Kino à chaque essai. L’écran de salon attendu est resté vide, avec le message « Commande inconnue ui_enumeratesaved ». Le lien entre cette erreur et l’écran vide reste à établir.

| État juste avant « Créer partie » | Essais | Indicateurs après création | Lignes de chargement de `default_xboxlive_sp.cfg` avant la première lecture |
|---|---:|---|---:|
| System Link désactivé | 2 | Hôte actif, groupe System Link inactif | 2 par essai |
| System Link activé, option privée désactivée | 2 | Hôte et groupe System Link actifs | 2 par essai |
| System Link et option privée activés | 1 | Hôte et groupe System Link actifs | 0 |

Dans les cinq cas, `onlinegame` valait **1 avant et après** la création. Au deuxième lancement, l’option `+set systemlink 1` avait donné `systemlink 1`, `onlinegame 0`, `zombiemode 0` et `party_host 0` en tout début de chargement. À la première lecture dans Zombies, les deux premiers réglages étaient déjà revenus à 0 et 1.

#### Créer le groupe Kino en System Link avec onlinegame à 0

Sur T5 Co-Op r5369, le [bouton Zombies du menu PC](https://github.com/plutoniummod/client-raw-assets/blob/master/t5/ui/main.menu) ouvre `main_online`. La définition locale de ce menu dans `frontend.ff` contient `setdvar onlinegame "1"`. REA et Ghidra ont aussi repéré des commandes d’ouverture et d’initialisation en ligne dans Plutonium. Une référence statique ne suffit pas à attribuer un changement à une fonction. La mesure en jeu isole la bascule avant la sélection de « En ligne », même si System Link est déjà actif.

| Étape sur le fixe | systemlink | onlinegame | zombiemode | Hôte, groupe LAN, hôte LAN |
|---|---:|---:|---:|---|
| Menu principal au démarrage | 0 | 0 | 0 | 0, 0, 0 |
| Entrée Zombies habituelle | 0 | 1 | 1 | 0, 0, 0 |
| Ouverture de `main_online` avec System Link déjà actif | 1 | 1 | 1 | 0, 0, 0 |
| Autre démarrage, F9 depuis le menu principal | 1 | 0 | 1 | 0, 0, 0 |
| Créer partie sur Kino, après stabilisation | 1 | 0 | 1 | 1, 1, 1 |
| Échap depuis le salon de test | 1 | 0 | 1 | 0, 0, 0 |

Les trois indicateurs sont `party_host`, `systemlinkparty` et `systemlinkpartyandhost`. Avec la seule console, on pouvait obtenir trois 1 tout en gardant `zombiemode` à 0. Le [lecteur de statut](../tools/lan_bridge/lan_menu/status.py) rejette ce cas. Le menu compilé sélectionne Zombies et ouvre directement le volet natif `systemlink_flyout`. Le jeu exécute lui-même `default_systemlink.cfg` et démarre le groupe. Le journal a confirmé la demande de création puis la modification de session. Le mod laisse `onlinegame` à sa valeur initiale. La [restriction de console de Plutonium](https://plutonium.pw/docs/changelog/#r4855) reste en place.

**Utilisation sur PC Windows** avec Python 3.10 ou plus récent et les fichiers BO1 et Plutonium déjà installés. Fermer BO1 avant de lancer cet essai. Pour installer le mod sur une autre machine, depuis la racine du projet, exécuter une fois la commande suivante.

```powershell
python -B tools/lan_bridge/lan_menu/run.py --install
```

1. Ouvrir [Kino-LAN.cmd](../Kino-LAN.cmd). Pour une bibliothèque Steam personnalisée, passer `--game "chemin du dossier contenant BlackOps.exe"` à `run.py` pour l’installation et pour `--launch`.
2. Attendre le menu principal où figurent Campagne et Zombies. Appuyer sur **F9 avant de choisir Zombies**, puis **Créer partie**. Si Zombies a déjà été ouvert, redémarrer ce profil.
3. Attendre l’écran « Kino der Toten ». **F6** déclenche une nouvelle lecture. Consulter le bilan dans la fenêtre du lanceur. La ligne transitoire « Commande inconnue ui_enumeratesaved » vient du bouton natif de création. Elle subsiste même quand les indicateurs sont corrects.
4. **Échap** quitte le groupe et revient au volet LAN. **F8** revient au menu principal, y compris si un second appui sur Échap a laissé le téléviseur vide. Fermer le jeu et repasser par le lancement Plutonium connecté habituel pour les [invitations entre amis](https://plutonium.pw/docs/custom-games/#t5). Le [mode -lan](https://plutonium.pw/docs/game-features/command-line/lan/) n’utilise pas les services de compte en ligne.

L’écran de test indique la carte choisie. Seule la lecture du journal confirme le rôle de l’hôte. Aucun compteur de joueurs n’est simulé. Le premier mod compilé a répondu à une demande locale de réglages par `connectRes` (89 octets, `frontend`, `zom`). Ni `getinfo xxx` ni `2getinfo xxx` n’ont reçu de réponse sur la boucle locale en deux secondes par demande. Cela ne mesure pas la découverte depuis un autre appareil.

Le [générateur](../tools/lan_bridge/lan_menu/build.py) écrit deux menus originaux au format PC T5 473 d’après les [structures T5 publiques](https://github.com/Laupetin/OpenAssetTools/blob/main/src/Common/Game/T5/T5_Assets.h). Il ne lit aucun fichier du jeu et n’intègre aucun menu d’origine. L’installation refuse un dossier différent. Pour retirer le mod, une fois BO1 fermé, déplacer uniquement `%LOCALAPPDATA%\Plutonium\storage\t5\mods\t5zr_link` hors de la liste des mods. Chaque lancement produit un profil privé sous `.lan-bridge-local/kino_lan_menu_*` avec son journal local. Ne pas publier ces répertoires. Le lanceur ne modifie aucun exécutable et n’active aucun relais.

#### Recherche depuis un deuxième PC sans annonce de la passerelle

Le fixe hébergeait le groupe Kino avec `onlinegame 0`. Sur le portable, **Rejoindre partie** a laissé le téléviseur vide. Après F8, `localservers` n’a eu aucun effet visible. En 150 secondes, le Debian n’a reçu aucune diffusion IPv4 des deux PC sur les ports UDP 3074, 17476 et 28960 à 28969, en diffusion limitée ou vers l’adresse de diffusion du sous-réseau. Cette écoute ne couvrait pas les échanges directs.

Lors d’un contrôle séparé, le portable a lancé `connect` vers le port 28964 du fixe. Aucune manche n’avait été lancée.

| Étape | Fixe | Portable |
|---|---|---|
| Connexion directe | Une demande `connectReq` et une indication d’envoi de réponse | Réception de `connectRes` |
| Vérification du mod | Demande d’informations reçue, réponse annoncée | Réponse reçue, aucun fichier à télécharger |
| Entrée dans le jeu | Aucune trace de `joinParty` ni d’admission | Tentative de connexion au serveur, déconnexion, chargement de `frontend`, puis « Impossible de rejoindre une partie en cours » |

Le bilan du portable ne contient aucun `joinParty`. La carte `zombie_theater` figure dans les réglages, sans chargement effectif. Le texte français correspond à `EXE_ERR_CANNOTJOININPROGRESS` dans `fr_code_post_gfx.ff`. Des erreurs d’ouverture de fichiers de menu sont apparues après le refus sur le portable. Le fixe a aussi signalé des fichiers de menu introuvables avant de créer le groupe. Leur rôle dans l’échec reste indéterminé.

Cet essai confirme l’échange direct entre les deux PC. Pour la suite, chercher une action de l’interface qui demande à rejoindre un **groupe**. Le critère de réussite intermédiaire est une demande de groupe observée chez l’hôte, puis une admission et deux joueurs dans le salon avant le chargement de Kino.

Dans les archives examinées, `ui_mp.ff` et `plutonium_ui.ff` utilisent `uiScript RefreshServers` et `uiScript JoinServer` dans le navigateur de serveurs. Aucune des deux actions n’a été retrouvée dans `frontend.ff`. Son bouton LAN redirige vers `menu_systemlink`, tandis que `JoinsessionInProgress` y utilise le joueur sélectionné. Un essai de `RefreshServers` depuis un menu de test devra vérifier la présence d’une recherche locale avant de tenter une sélection. La présence de ces noms dans `t5sp.exe` ne confirme pas leur fonctionnement en Zombies.

Pour refaire la mesure sans envoyer de paquet depuis l’outil, utiliser le nom du profil isolé créé par le lanceur. Remplacer `kino_lan_menu_exemple` par son nom réel.

```powershell
python -B tools/lan_bridge/party_events.py --watch-seconds 60 --lan-profile kino_lan_menu_exemple --notify-ready
```

Le lecteur suit le journal du mod pour ces profils et celui de `main` pour les anciens profils LAN. Les indicateurs du bilan donnent les événements observés, sans chronologie. Pour vérifier l’admission, comparer avec les événements côté invité et le nombre de joueurs dans le salon. Les invitations mixtes et l’entrée d’une PlayStation dans ce groupe restent à tester.

#### Vérifier le lancement de la recherche locale sur le fixe

L’analyse statique de `t5sp.exe` relie `uiScript RefreshServers` à l’écriture de `ui_lastServerRefresh_%i`, puis à `localservers` pour la source 0. Une autre action, `uiScript JoinServer`, vérifie la sélection dans la liste et peut appeler `CL_ConnectParty`. Le premier essai vise uniquement l’actualisation. Les résultats des essais d’entrée figurent plus bas.

Le profil de recherche se lance séparément du menu hôte, une fois BO1 fermé.

```powershell
python -B tools/lan_bridge/lan_menu/run.py --install --launch --search-probe
```

Le mod de diagnostic occupe `mods/t5zr_scan`. Il conserve ses réglages dans un nouveau profil local `kino_lan_scan_*`. Le menu hôte `t5zr_link` et le profil connecté restent inchangés. Pour le retirer, quitter BO1 puis déplacer le seul dossier `t5zr_scan` hors de la liste des mods.

1. Au menu principal, avant Zombies, appuyer sur **F9** puis **F6**. Laisser le volet ouvert sans créer de salon. Attendre la confirmation de la source 0 et de l’absence de groupe. Si le profil signale déjà une heure de recherche, relever cette valeur pour la comparaison.
2. Démarrer les compteurs externes et laisser un intervalle au repos. Le lanceur ne démarre aucune observation réseau.
3. Appuyer une seule fois sur **F7**. Le menu exécute `uiScript RefreshServers` puis `zrscan.cfg`, qui désactive F7 et relit les réglages. **F6** permet de les relire sans actualiser. La présence d’une heure ne prouve pas qu’elle vient de changer.
4. Comparer les deux relevés de l’heure de recherche et les compteurs. Revenir au menu avec **F8**. Aucune sélection de serveur n’est automatique.

Sur r5369, le jeu a renseigné l’heure au premier essai, puis l’a changée au second. La source est restée à 0, avec Zombies et System Link actifs et `onlinegame` à 0. Les deux écoutes de 70 secondes sur Debian n’ont vu aucune diffusion du fixe sur les mêmes ports que le contrôle à deux PC. Lors du second essai, PktMon en mode compteurs seuls sur les interfaces réseau n’a affiché aucune ligne de trafic correspondante. Ses filtres initiaux ont été rétablis. Un témoin positif reste nécessaire pour valider la chaîne de mesure. Le test ne permet pas de trancher sur les autres ports, l’unicast ou l’admission.

#### Tester l’entrée dans le groupe avant le lancement de Kino

Sur **T5 Co-Op r5369**, le composant de liste des serveurs du lanceur associe `localservers` à une fonction qui retourne immédiatement. Deux autres fonctions du même composant renvoient le texte `test` et le nombre 100. Sur le fixe, six lignes visibles affichaient déjà `test` dans chaque colonne avant la moindre recherche. Le jeu a signalé un changement de sélection dès l’ouverture, sans clic. C’est une explication probable du silence de la recherche sur cette version. L’analyse statique ne prouve pas quel gestionnaire traite chaque commande en cours d’exécution.

Le code PC de BO1 contrôle l’index de la sélection, la liste et le mod avant de tenter l’entrée via `uiScript JoinServer`. Avec la source 0, il consulte la liste locale. La fonction interne `CL_ConnectParty` peut revenir avant son premier message. Le menu utilise uniquement l’action UI du jeu. La commande console `connect` a déjà produit une réponse directe puis une erreur de partie en cours sur le portable, sans trace de `joinParty`.

**Menu v3.** Les lignes de démonstration et le double-clic ont été retirés. Le menu indique comment consulter le résultat. Les nombres viennent de la console du jeu et, dans le pack Debian, de la fenêtre de synchronisation du portable. Ces compteurs ne donnent pas le nom de l’hôte. Vérifier séparément que le sélecteur du fixe a répondu à la recherche en cours.

**Essai à deux PC.** Fermer BO1 sur les deux machines. Utiliser la même version de `mods/t5zr_party` des deux côtés. Le profil de test est séparé du profil connecté. Les invitations Amis et le mod de sauvegarde restent hors de cet essai.

**Variante expérimentale pour le portable.** Dans le salon LAN, revenir en arrière avec Échap a arrêté le groupe avant la recherche. Pour conserver le groupe lors de l’ouverture de la liste, préparer un ZIP distinct à partir du dépôt.

```powershell
python -B tools/lan_bridge/lan_menu/run.py --pack-portable .lan-bridge-local/Kino-Portable-Salon.zip --from-lobby
```

Cette variante locale utilise le même `mod.ff` que le pack v3. Sur le portable, lancer le pack puis choisir **F9 → Créer partie** avant Zombies. Le menu du salon demande l’ouverture du navigateur. Les lectures de statut, l’actualisation et le retour utilisent une configuration séparée pour éviter de rouvrir le menu en boucle. La recherche et la confirmation restent manuelles. Pour retrouver le parcours habituel, utiliser le pack standard sur un nouveau profil.

**English guest variant.** With the optional `--from-lobby` pack, choose **Create game** from the F9 menu on the laptop. The LAN lobby opens the browser without first leaving the group. Status reads, refresh and return use a separate configuration. This option starts neither a search nor a join and does not change the host or enable uploads.

**Parcours standard**

1. Sur le fixe, lancer `Kino-Party.cmd`. Au menu principal, avant Zombies, appuyer sur **F9** puis choisir **Créer partie**. Utiliser **F6** pour vérifier que le lanceur confirme l’hôte LAN de Kino. Rester au salon.
2. Sur le portable, extraire tous les fichiers du ZIP dans un nouveau dossier, puis lancer `Kino-Portable.cmd`. Au menu principal, appuyer sur **F9**, puis **F5** pour ouvrir « Recherche locale ».
3. Quand le sélecteur du fixe écoute, appuyer une fois sur **R**. La commande de secours est `openmenu t5zr_refresh` dans la console ². Vérifier le résultat de cette actualisation dans la console. L’ancien pack utilisait **F7**. En cas de doute, revenir au menu avec **Échap**.
4. Seulement si le jeu compte un unique serveur et que l’hôte attendu est vérifié, **C** ouvre la confirmation. La commande de secours est `openmenu t5zr_confirm`. **Échap** annule. **Y** demande au jeu d’exécuter `uiScript JoinServer`. Annuler toute proposition de téléchargement ou de changement de mod. Ne pas lancer la carte.
5. Relever le nombre de joueurs des deux côtés. Sur le portable, ouvrir `Kino-Journal.cmd` après la fermeture du jeu. Il lit le journal complet du dernier profil de chaque type et crée des copies locales. Il fonctionne aussi seul pour l’ancien test `connect`, avant de relancer BO1.

**Journaux privés.** Le lecteur ne lance aucun client. Il affiche uniquement les catégories connues des lignes complètes, dans l’ordre du journal. Les copies intégrales, y compris les identifiants et adresses que le jeu peut y avoir écrits, restent dans `%LOCALAPPDATA%\T5ZR-Kino`. Elles portent les préfixes `kino-portable-` pour l’ancien test et `kino-party-` pour le nouveau. Ne pas les publier. `report_unavailable` signale un journal absent ou inaccessible, ce qui est normal pour un profil jamais lancé. `no_markers` signifie qu’aucune catégorie connue n’a été reconnue.

Pour lire uniquement le nouveau profil sans créer de copie, utiliser `.\Kino-Portable.cmd --report`. Pour le copier sans afficher les événements, utiliser `.\Kino-Portable.cmd --export`. Ajouter `--legacy` à l’une de ces commandes pour cibler uniquement le dernier profil de l’ancien essai.

| Indice | Interprétation |
| --- | --- |
| `ui_refresh_requested` | Le menu a demandé une actualisation. Le réseau reste à vérifier. |
| `browser_listed`, `browser_filtered` | Nombre de serveurs et de joueurs annoncés, puis nombre éventuel d’entrées filtrées. |
| `secure_socket_timeout`, `empty_endpoint_reported`, `host_unreachable` | Expiration de la connexion, adresse de remplacement dans l’erreur, puis erreur d’hôte inaccessible. Ces messages ne prouvent pas la destination réelle des paquets. |
| `ui_selection_changed`, `ui_confirmation_requested`, `ui_confirm_pressed` | Étapes du menu. Les scripts de diagnostic peuvent être consignés avec un décalage. |
| `connect_party_called`, `potential_host_set`, `join_attempt` | Le client a signalé une étape interne de connexion au groupe. |
| `join_received`, `member_accepted` | Le fixe a reçu une demande ou accepté un membre. Le lanceur signale chaque étape une fois par lancement. |
| `joined_lobby` et 2/4 sur les deux PC avant la carte | Entrée au salon confirmée pour cette configuration PC. La compatibilité PlayStation reste à tester séparément. |

Pour reconstruire le pack sans lancer BO1, choisir une destination absente. La commande refuse de remplacer un ZIP existant.

```powershell
python -B tools/lan_bridge/lan_menu/run.py --pack-portable .lan-bridge-local/Kino-Party-Portable-v3.zip
```

La mise à jour automatique accepte uniquement le menu v2 connu avec sa description intacte et sans fichier supplémentaire. Sur chaque PC, elle conserve le fichier précédent dans `storage/t5/t5zr_party-backup-*/mod.ff`. Pour revenir à la v2, quitter le jeu et restaurer cette copie dans `storage/t5/mods/t5zr_party` avant de réutiliser le lanceur v2. Les profils de test du fixe restent dans `.lan-bridge-local/kino_lan_party_*`, ceux du portable dans `%LOCALAPPDATA%\T5ZR-Kino\party_*`.

**English summary.** T5 Co-Op r5369 showed sample rows even before a search. Version 3 removes that list and the double-click action. F9 and F5 open the guest screen. R requests a refresh. Check the game console or the private pack’s sync window for the current counts. Only proceed with a single listed server and a verified host. C opens the confirmation dialog, Escape cancels and Y requests `JoinServer`. The console fallbacks are `openmenu t5zr_refresh` and `openmenu t5zr_confirm`. Never start the map during the test. The launcher backs up the exact known v2 menu before upgrading it and refuses unrelated files.

#### Création et publication du salon sur les deux PC

**T5 Co-Op r5369, avant le chargement de Kino.** Le fixe a créé un groupe avec `systemlink 1` et `onlinegame 0`. Il répond à `2getinfo` par diffusion UDP. Windows envoyait cette réponse sur la carte virtuelle WSL. Pendant sa suspension temporaire, le Debian a reçu deux fois la fiche native. La carte a ensuite été réactivée.

L’analyse statique dans Ghidra relie `xstartpartyhost` à `PartyHost_StartParty`, puis à la demande `dwCreateSession`. Dans le binaire PC étudié, `getinfo` et `2getinfo` empruntent des chemins différents. Le second passe par la table des commandes du groupe. La trace `lan_party_query` apparaît avant les contrôles du rôle et du mode. Le code de réponse du groupe prévoit une diffusion. Une version modifiée du client peut se comporter autrement à l’exécution.

| Premiers contrôles sur UDP 28964, avant identification de la route WSL | Observation |
| --- | --- |
| Deux requêtes distinctes du Debian, `getinfo xxx` puis `2getinfo xxx` | Aucune fiche reçue pendant les deux secondes de chaque essai. |
| Contrôle sur la même socket Linux | `connectReq` a reçu `connectRes` en unicast pour le profil Kino au menu. La recherche de groupe suivante a atteint le gestionnaire du fixe avec `party_debug 1`. Aucune fiche reçue. |
| Recherche de groupe isolée, compteurs PktMon sur le fixe | Un paquet dans un sens et zéro dans l’autre sur les interfaces filtrées. Le filtre couvrait le Debian et les deux adresses de diffusion IPv4 sur les ports 3074, 17476, 28960 et 28964. Les autres trajets restent inconnus. |

Pour reproduire la mesure depuis un poste Linux sur le même LAN privé /24, réserver le port UDP 28964 et utiliser uniquement son propre hôte. Une réponse du jeu peut être visible sur le LAN. Le script ne renvoie que des catégories et la présence de champs. Il ne retransmet aucune fiche. `--compare` compare les deux demandes, `--control` vérifie d’abord les réglages et `--party-only` limite la mesure à une recherche. Si le diagnostic de groupe est utilisé, rétablir sa valeur initiale. Garder `showpackets` désactivé pour éviter de journaliser les réponses.

```sh
python3 -I -B tools/lan_bridge/lan_menu/native_lobby.py "$KINO_HOST" --control
```

**Essai avec WSL actif.** Le sélecteur du fixe a transmis la fiche native au seul portable, puis a répondu à son `getinfo xxx`. **R** a donné un serveur et un joueur. **C** puis **Y** ont déclenché `CL_ConnectParty`. Le fixe est resté à **1/4** dans chaque essai.

| Fiche transmise | Résultat sur le portable |
| --- | --- |
| Fiche originale du jeu | L’erreur affichait une adresse de boucle locale et le port 524. |
| Quatrième IPv4 remplacée par celle du fixe sur le LAN | Le jeu signale une adresse en attente, annonce un délai de cinq secondes, puis affiche une expiration et une adresse vide. Même résultat après redémarrage du client. |
| Même correction et deux emplacements LAN libres complétés | Même séquence et même adresse vide. |
| Port de recherche 28965 aussi annoncé pour la session | Le relais a répondu à la demande du navigateur. Il a transmis zéro datagramme de session dans les deux sens. La première version ne comptait pas les messages écartés. |

Dans le binaire PC étudié, le formateur du message inverse les deux octets du port. Une valeur de 3074 peut donc s’afficher comme 524. Le constructeur d’une adresse vide produit aussi le motif observé après expiration. Ni l’adresse affichée ni le délai annoncé ne constituent une mesure du trafic. Sur le dernier profil neuf, PktMon a compté zéro paquet **UDP 3074 vers 3074** pendant 42 secondes sur les cartes du fixe. Cette mesure ne couvre pas les autres couples de ports. Aucun essai PS5 dans cette série.

**Contrôle avec le même menu sur les deux PC.** Sur le fixe, PktMon a filtré les échanges UDP entre les deux machines avec au moins un port parmi 3074, 28964 ou 28965. Les compteurs partaient de zéro. Après **R**, ils indiquaient une requête et une réponse. Après **C** et **Y**, ils étaient inchangés. Le relais n’a reçu aucun nouveau datagramme du portable, même sur un port source inattendu. Le journal du portable montre l’appel de `CL_ConnectParty`, puis une expiration, une adresse vide et `WSAENETUNREACH`. Cette dernière ligne est postérieure à l’échec. La mesure sur le fixe ne suffit pas à établir ce que le portable a émis.

**Mesure sur le portable.** Lors d’un autre essai, PktMon a converti deux trames de 75 et 353 octets, sans rejet signalé. Ces tailles correspondent à l’aller-retour de recherche observé sur le fixe lors du premier essai. Les 42 premiers octets ne contenaient pas la paire d’adresses attendue aux emplacements Ethernet/IPv4. Le lecteur initial affichait donc des zéros même pour la recherche. Aucune troisième trame n’a été observée sur les cartes et ports surveillés. La destination de la tentative reste inconnue. Ce contrôle ne couvre pas toutes les interfaces, la boucle locale ni les autres ports source.

**Comparaison de la quatrième adresse.** Deux essais sur le portable ont utilisé les mêmes trois adresses LAN du fixe, avec son port de session 3074. Dans les deux cas, **R** a trouvé un seul salon à 1/4, **C** a ouvert le dialogue et **Y** a déclenché `CL_ConnectParty`. PktMon a compté un paquet émis et un reçu pendant la recherche, puis aucun changement après **C** et **Y** sur les cartes surveillées, avec les filtres UDP du portable sur 3074 et 28964. Les deux mesures ont duré 74 secondes chacune, sans enregistrement des paquets.

| Quatrième emplacement de la fiche du fixe | Résultat dans BO1 sur le portable |
| --- | --- |
| Boucle locale publiée par BO1 | Échec immédiat. Le journal signale la boucle locale. |
| Adresse LAN du fixe | Enregistrement d’une adresse en attente, expiration après cinq secondes, puis erreur réseau. |

Ce changement a modifié le comportement du client. Aucun des deux essais ne montre une demande d’entrée reçue par l’hôte. Le dernier compteur de découverte à 1/4 ne valide pas une entrée.

**Mesure Windows sur tous les composants.** Un nouvel essai avec les quatre adresses LAN identiques a utilisé les compteurs seuls de PktMon sur le portable. Les composants qui ont vu la recherche ont enregistré un aller-retour. Leurs compteurs sont restés inchangés pendant les 16,7 secondes observées après **Y**. Aucun rejet relevé sur les filtres UDP 3074 et 28964, aucun autre port UDP du jeu observé pendant les relevés. Les compteurs de composants différents peuvent décrire le même paquet. Il ne faut pas les additionner. Ce test laisse ouverts les cas d’un échange interne au processus ou hors du périmètre des filtres.

**Connexion directe avec le même menu.** Les deux PC utilisaient le profil LAN `t5zr_party`. Sur le port de jeu 28964, le fixe a reçu la demande de connexion puis la demande d’informations sur le mod. Le portable a reçu `connectRes`, puis `mod dl` sans fichier à télécharger. Il est revenu à `frontend` avec « Impossible de rejoindre une partie en cours ». Aucun appel entrant `joinParty` n’a été observé. Le contrôle `--native-count` effectué ensuite sur le fixe indiquait toujours 1/4. Le jeu n’avait pas chargé Kino.

**Choix de l’interface de l’invité.** Sur un profil isolé et sans synchronisation des journaux, le paramètre de lancement `+set net_ip` avec l’IPv4 LAN du portable a lié UDP 28964 à cette adresse. Le même processus gardait UDP 3074 sur toutes les interfaces. Avec `--native-lan-party`, le portable a trouvé le salon à 1/4 puis a signalé l’expiration de la connexion. La nouvelle fiche du fixe est restée à 1/4. Ce paramètre seul ne suffit pas pour l’entrée dans le groupe.

**Transport de l’invité avant R.** Le journal du fixe indique `com_useRawUDP 0` au démarrage connecté et `1` au démarrage LAN. Sur le portable en LAN, BO1 a accepté la valeur 0 et conservé `systemlink 1` et `onlinegame 0`. Avec une réponse sur demande, puis avec un envoi préalable, le sélecteur n’a traité aucune requête de recherche valide en deux fenêtres de 120 secondes. À chaque fois le navigateur a signalé un salon filtré et zéro serveur affiché. Aucune entrée tentée. Cela ne permet pas de déduire le transport effectivement négocié. Le [correctif LAN de la version r5124](https://plutonium.pw/docs/changelog/#r5124) concerne T4. Les essais décrits ici ont été faits sur T5 r5369.

**Transport de l’invité après R.** Deux profils neufs ont conservé la configuration LAN d’origine pendant la découverte. Dans les deux essais, le navigateur a trouvé un seul salon à 1/4. Le portable a ensuite relu `com_useRawUDP 0` à l’ouverture du dialogue **C**. Les deux fichiers temporaires ont été restaurés avant **Y**.

| Adresse de session annoncée | Observation après confirmation |
| --- | --- |
| Fixe, UDP 3074 | `CL_ConnectParty` puis expiration. Aucune entrée observée. La nouvelle fiche du fixe indique 1/4. |
| Relais du fixe, UDP 28965 | **Y** à 30,7 s après **R**. Écoute pendant 89,5 s après la réponse à **R**. Zéro datagramme de session reçu ou écarté par le relais. Même expiration et fiche à 1/4. |

Le relais était encore actif pendant la tentative. Le journal de l’invité indique une expiration avant toute trace de `joinParty`. L’adresse affichée après l’échec ne permet pas de désigner une destination réseau. Aucun de ces réglages expérimentaux ne fait partie du lancement normal.

**Retour aux réglages initiaux.** Sur un profil neuf du portable sans adresse imposée, les ports de jeu et de session étaient de nouveau ouverts sur toutes les interfaces. Une recherche de contrôle via le sélecteur a retrouvé un seul salon avec un joueur, sans filtrage. Le port temporaire du relais a été fermé après l’essai.

**Console externe facultative.** Pour une nouvelle session de test sur le fixe, lancer `Kino-Party.cmd --interactive-console` ou ajouter `--interactive-console` à `--launch --party` dans le lanceur Python. Le lanceur demande alors une fenêtre séparée pour [la console de Plutonium](https://forum.plutonium.pw/topic/29317/b01-can-t-open-console). Vérifier l’invite avec `shortversion`. L’option Plutonium [`-raw-console`](https://plutonium.pw/docs/game-features/command-line/raw-console/) supprime cette invite. Par défaut, le lanceur du fixe masque la fenêtre. La console peut afficher des données privées.

**Reproduire la découverte.** Sur un LAN privé /24 de confiance, garder le fixe seul dans le salon et appuyer sur **F6** ou saisir `exec zrfront.cfg` dans la console du jeu. Utiliser le nom du dossier de profil (`$PROFIL`), le nom temporaire du salon (`$NOM`) et les adresses LAN des deux PC. Choisir une seule option par commande. Sur le portable, ouvrir la recherche avec **F9** puis **F5**. Pour les modes de transmission, attendre que le sélecteur écoute puis appuyer sur **R**. Il attend au plus 120 secondes une seule demande du portable.

```powershell
python -B tools/lan_bridge/lan_menu/select_host.py $PROFIL $IP_FIXE $IP_PORTABLE --native-local
python -B tools/lan_bridge/lan_menu/select_host.py $PROFIL $IP_FIXE $IP_PORTABLE --native-party $NOM
```

| Option | Comportement |
| --- | --- |
| `--native-local` | Déterminer par quelle interface la réponse revient au fixe, sans la transférer. |
| `--console-check $NOM` | Construire en mémoire la fiche de découverte 3145 du salon LAN 1/4, vérifier ses champs et sa somme de contrôle. Aucun transfert au pair. |
| `--console-preview $NOM` | Répondre à une recherche de l’appareil choisi sans les trois champs de session. Permet de mesurer le trajet seul. |
| `--console-once $NOM` | Sur un LAN de confiance uniquement, envoyer une fiche d’invitation au pair désigné après sa recherche valide sur UDP 17476. Elle indique le port 3074 du fixe. |
| `--console-relay $NOM` | Annoncer le port temporaire lié au LAN du fixe. Après vérification d’adresse, transmettre les messages de session au port 3074 du fixe pendant 15 s au plus, avec 12 messages maximum par sens. |
| `--console-loopback $NOM` | Sur la boucle locale, transmettre vers 3074 et compter séparément les retours des autres ports, sans les relayer. |
| `--console-loopback-retries $NOM` | En plus de la demande initiale, transmettre sur le même socket jusqu’à cinq copies identiques reçues du même client avant la première réponse. Les plafonds de 15 s et 12 messages par sens restent actifs. |
| `--console-receive $NOM` | Même relais avec port de boucle locale réservé et [observateur Windows facultatif](#contrôle-windows-facultatif). L’annonce exige un témoin valide. |
| `--native-count $NOM` | Demander une nouvelle fiche au jeu du fixe et afficher seulement le nombre de places occupées de 1/4 à 4/4. Le sélecteur ne la transfère pas. Les modes d’envoi restent limités à 1/4. |
| `--native-party $NOM` | Transmettre la fiche intacte dès le départ puis sur demande. |
| `--native-reply $NOM` | Transmettre la fiche intacte uniquement sur demande. |
| `--native-lan-party $NOM` | Remplacer la quatrième IPv4 de boucle locale par celle du fixe, puis transmettre au départ et sur demande. |
| `--native-lan-reply $NOM` | Appliquer le même remplacement uniquement sur demande. |
| `--native-fill-reply $NOM` | Sur demande, effectuer ce remplacement et compléter les deux emplacements LAN vides. |
| `--native-local-slots-reply $NOM` | Sur demande, compléter uniquement les deux emplacements LAN vides avec le premier point de terminaison du fixe. Conserver la quatrième adresse d’origine. |
| `--native-join $NOM` | Répondre à R avec le port de recherche du fixe comme destination de session, puis attendre la tentative. |
| `--native-join-start $NOM` | Même contrôle avec une fiche initiale pour un navigateur neuf. Attendre la réponse à R avant toute tentative. |

**Entrée au salon.** Pour les deux essais `--native-join`, vérifier la réponse à R et le bilan du portable (un serveur, un joueur) avant **C** puis **Y**. Le relais ne transmet que les datagrammes intacts entre les ports 3074 des deux jeux, au plus 12 par sens et pendant 15 secondes à partir du premier datagramme accepté. Durée totale maximale de 120 secondes. Il compte séparément les nouvelles recherches et les messages du portable écartés par port ou taille. Ne lancer aucune manche.

Sur le fixe, refaire **F6** ou `exec zrfront.cfg` après la tentative. La fenêtre du lanceur affiche le dernier `party_playerCount` du profil hôte quand le relevé est complet. Le compteur de découverte du portable décrit la fiche reçue avant la tentative. Pour valider le 2/4, vérifier que les deux jeux sont dans le même groupe avant le chargement de la carte.

**Contrôle du trajet PlayStation avec le portable.** Le fixe a répondu à `2getinfo` avec une fiche native de 293 octets à 1/4. Le contrôle `--console-check` a construit en mémoire une fiche de 260 octets. Il conserve les deux champs d’invitation fournis par le jeu, convertit l’adresse du fixe au format expérimental de la passerelle et annonce 3145 pour la découverte uniquement. Les réponses d’un salon hébergé par la console faisaient 267 octets. Leur longueur ne suffit pas à valider ce format.

Le portable a ensuite envoyé une recherche de 20 octets sur UDP 17476. En mode `--console-preview`, il a reçu en 125 ms une réponse de 135 octets avec somme de contrôle, version, carte et occupation conformes. Les trois champs privés étaient absents. Cette mesure valide un aller-retour en unicast sur les deux PC. La PS5 a ensuite affiché la fiche complète lors des [essais du salon avant la manche](#passerelle-du-salon-lan-avant-la-manche).

**Contrôle de la connexion sur le portable.** Avec `party_debug 1` et `showpackets 0`, le jeu a enregistré une adresse en attente, appelé `CL_ConnectParty`, arrêté les groupes, puis signalé une expiration du socket. L’erreur `WSAENETUNREACH` est apparue après l’abandon. Le journal ne montre ni préparation de demande de place ni passage au délai de réponse du groupe. Le fixe a répondu à la recherche et sa fiche est restée à 1/4. Les deux variables ont retrouvé la valeur 0.

**Après création puis fermeture du groupe invité.** Le portable avait exécuté `default_systemlink.cfg` deux fois depuis son démarrage. À la recherche, ses trois indicateurs de groupe étaient à zéro avec `systemlink 1` et `onlinegame 0`. La requête du portable a reçu une réponse du fixe. BO1 a compté un serveur et un joueur. Le dialogue a été ouvert 14,7 s après la recherche et la validation a eu lieu à 109,9 s. Le socket a expiré avant toute demande de place visible. Le fixe est resté à 1/4.

**Avec le groupe du portable encore actif.** La recherche ouverte depuis le salon a conservé les trois indicateurs à 1. Le sélecteur du fixe a répondu à une demande et le portable a vu un serveur avec un joueur. Le journal du portable ne nommait pas la ligne sélectionnée. Après confirmation, `CL_ConnectParty` a arrêté le groupe local et nettoyé ses membres. Le socket a ensuite expiré avant toute demande de place visible. Une nouvelle lecture du jeu sur le fixe indiquait 1/4. Ce parcours a été testé en adaptant temporairement la configuration du profil, puis en rétablissant ses fichiers. Le ZIP expérimental reproduit ce parcours avec une lecture de statut séparée. Il a été contrôlé hors jeu.

**Stabilité de l’annonce.** À 36 secondes puis à 120 secondes d’intervalle, les deux fiches natives de chaque paire étaient identiques, de même que les deux conversions pour la console. La comparaison a eu lieu en mémoire. Elle ne mesure pas la durée de validité d’une invitation.

**English connection check.** The guest reached `CL_ConnectParty` with an unresolved address. Its socket timed out, followed by a connection abort and then `WSAENETUNREACH`. Creating and leaving a local group first loaded the stock LAN configuration. Keeping the guest group active during discovery also failed. On confirmation, the game stopped that group before the timeout. The selector on the desktop answered one request, although the guest log did not identify the selected row. Neither trial logged a room request. The desktop remained at 1/4. Two separate listing comparisons at 36 and 120 seconds showed no byte changes within each pair.

**Confidentialité.** Même avec `--native-local`, BO1 peut diffuser une fiche contenant des champs privés de session aux appareils du LAN. Le sélecteur réserve ses propres annonces au pair désigné. Les modes console n’acceptent qu’une demande valide de cette IPv4 sur UDP 17476 pendant 120 secondes au maximum. La cible de session reste le fixe sur UDP 3074. Ne publier ni les fiches, ni les journaux bruts, ni les paramètres privés de lancement.

**English discovery check.** The desktop produced a live 293-byte LAN listing at 1/4. `--console-check` built a 260-byte experimental console listing in memory. `--console-preview` omitted the session fields. The laptop sent a 20-byte search and received this 135-byte public reply in 125 ms with a valid checksum and the expected map, version and occupancy. Both ends were PCs. In a later test, the PS5 displayed the full listing sent by `--console-once`. This mode advertises the host directly and cannot observe the subsequent session attempt.

**English results.** Before Kino loaded on r5369, Windows sent the host’s UDP reply to `2getinfo` through the WSL adapter. Debian received the native listing twice while that adapter was temporarily disabled. After reactivation, the desktop selector forwarded the listing to the laptop and answered its refresh. **R** showed one server and one player. **C** then **Y** reached `CL_ConnectParty`, but the host stayed at **1/4**.

The original error showed loopback port 524. The PC error formatter swaps the bytes of the port, so 3074 can appear as 524. Replacing the fourth IPv4 address with the host’s LAN address produced a five-second warning followed by a socket timeout and a blank address, even after restarting the laptop client. Filling both unused LAN slots gave the same result. The displayed address and warning do not establish the packet destination or elapsed time. On the final fresh profile, PktMon counted zero packets with **both UDP ports set to 3074** on the desktop adapters over 42 seconds. Other port pairs were outside this measurement. The test advertising port 28965 for both discovery and session traffic answered one refresh and forwarded zero session datagrams in either direction. That version did not count discarded datagrams. No PS5 test was run in this series.

**English usage.** On a trusted private /24 LAN, press **F6** or run `exec zrfront.cfg` on the lone host. Use the profile folder name and both LAN addresses with `--native-local` to check the broadcast interface. For other modes, add the temporary lobby name after the option. The `-party` modes send immediately and once on request. The `-reply` modes only answer a request. Open **F9** then **F5** on the laptop and press **R** during the 120-second window. The selector forwards discovery replies only to that laptop. BO1’s own broadcast can expose private session fields on the LAN. Keep listings, logs and local parameters private.

For a bounded join trial, use `--native-join-start` on a fresh browser or `--native-join` on an existing one. Both require a fresh request and reply. Confirm that the laptop lists exactly one server with one player before pressing **C** then **Y**. The relay forwards unchanged datagrams between the games’ UDP ports 3074 for at most 15 seconds from the first accepted packet, up to 12 in each direction within the overall 120-second limit. Repeat searches, other source ports and size rejects have separate counters. Do not start a match.

After the attempt, press **F6** or run `exec zrfront.cfg` on the desktop again. Its launcher displays the latest `party_playerCount` from a complete host readback. The laptop’s discovery count came from the listing before the attempt. Confirm 2/4 by checking that both players are in the same lobby before the map loads.

**Matching menus on both PCs.** Desktop NIC counters covered UDP traffic between these PCs with either port matching 3074, 28964 or 28965. Starting at zero, they recorded one request and one response after **R**. They did not change after **C** and **Y**. The relay saw no further laptop datagrams, even from unexpected source ports. The laptop logged `CL_ConnectParty`, a timeout, a placeholder address and then `WSAENETUNREACH`. The latter message followed the failure. Desktop counters cannot identify the destination of packets that never reached the desktop.

**Laptop measurement.** In a separate attempt, PktMon converted two frames of 75 and 353 bytes and reported no drops. These sizes match the desktop’s earlier search round trip. The first 42 bytes lacked the expected address pair at the Ethernet/IPv4 offsets. The original reader returned zero even for the known search. No third frame was observed on the monitored adapters and ports. The join destination is unresolved. The measurement does not cover every interface, loopback or other source ports.

**Fourth address comparison.** Both trials used the same desktop LAN endpoint on port 3074 in the first three slots. With `--native-local-slots-reply`, the fourth slot retained BO1’s original loopback address. The laptop reported loopback and failed immediately. With `--native-fill-reply`, the fourth slot held the desktop LAN endpoint. The laptop registered a pending address and timed out after five seconds. Both trials reached `CL_ConnectParty`. Each 74-second laptop NIC measurement counted one outgoing and one incoming packet during discovery, with no change after confirmation on the monitored UDP ports 3074 and 28964. Neither trial established a second player in the lobby. No packets were saved.

**Windows component counters.** A repeat with four identical LAN endpoints used PktMon counters across components on the laptop. Components that saw discovery recorded one round trip. Their counters did not change in the 16.7 seconds observed after **Y**. No drops matched the UDP 3074 and 28964 filters. No additional game UDP port was observed in the samples. A packet can appear at several components, so totals were kept separate. The counters cannot rule out in-process activity or traffic outside the filters.

**Direct connection with matching menus.** Both PCs ran the `t5zr_party` LAN profile. On game port 28964 the host received the connection and mod queries. The laptop received `connectRes` and `mod dl` with no files to download. It returned to `frontend` with a game-in-progress error. No inbound `joinParty` was observed. A fresh host listing still showed 1/4 before Kino loaded.

**Guest interface selection.** On a fresh guest profile with local logs only, setting `net_ip` to the laptop’s LAN address bound UDP 28964 to that interface. The same process still held UDP 3074 on all interfaces. With `--native-lan-party`, the laptop found a single lobby with one player, then timed out after confirmation. A new host listing still showed 1/4.

**Guest transport before refresh.** The desktop startup logs showed `com_useRawUDP 0` in online mode and `1` in LAN mode. The r5369 guest accepted 0 in LAN mode and retained `systemlink 1` and `onlinegame 0`. With and without an initial listing, the selector handled no matching refresh queries in two 120-second windows. Both searches reported one filtered server and zero displayed. No join was attempted. The setting alone cannot confirm the negotiated transport.

**Guest transport after refresh.** With the original guest settings during discovery, two fresh profiles each listed one server with one player. The guest read back `com_useRawUDP 0` when opening confirmation. Both temporary files were restored before **Y**. Both the desktop endpoint on UDP 3074 and the relay on UDP 28965 resulted in `CL_ConnectParty` and a timeout without an observed `joinParty`. In the relay trial, **Y** occurred 30.7 seconds after **R**. The relay continued listening for 89.5 seconds after the refresh response. It received no session datagrams and discarded no other guest datagrams during that interval. Both new host listings still showed 1/4. The experimental settings are absent from the normal launcher.

**Restoring the original settings.** A fresh laptop profile with no explicit interface again held both game ports on all interfaces. A final refresh through the selector found one server with one player and no filtering. The temporary relay port was closed after the test.

**Host checks.** Use `--native-count $NOM` to read the current occupancy from a new host listing. The selector prints only the count and does not forward the listing. Forwarding still requires 1/4. For a new desktop test, run `Kino-Party.cmd --interactive-console` to request a separate Plutonium window. Use `shortversion` to check the prompt and keep console output private.

#### Envoi ponctuel au portable

Le fixe peut proposer le compteur, le diagnostic `Kino-Trajet.ps1` ou une archive locale `Kino-Portable-Debian-vN.zip`. Les deux PC doivent être sur le même réseau privé /24. Utiliser uniquement un fichier préparé sur le fixe. Le récepteur SSH du Debian reste réservé au dépôt de journaux.

```powershell
python -B tools/lan_bridge/lan_menu/send_pack.py $IP_FIXE $IP_PORTABLE Kino-Compteur.cmd
```

Sur le portable, copier la commande affichée dans PowerShell depuis un dossier vide, puis saisir le code temporaire. Le lien accepte une seule connexion du portable et expire après deux minutes. Le client vérifie la clé du serveur HTTPS et le SHA-256 du fichier. Ouvrir le fichier manuellement seulement après confirmation. Si le pare-feu bloque la connexion, conserver les réglages et transférer le fichier par un canal privé existant. Ne publier ni archive privée, ni commande de transfert, ni code temporaire.

**English instructions.** Run the command on the desktop with the two private LAN addresses. Paste its generated command into PowerShell in an empty folder on the laptop, then enter the temporary code. The receiver checks the HTTPS public key and the file digest. Open the file manually only after successful verification. The one-use offer expires after two minutes and does not change firewall rules or SSH permissions.

**Mesure sur le portable.** Pour transférer le diagnostic, remplacer `Kino-Compteur.cmd` par `Kino-Trajet.ps1`. Une fois le fichier vérifié, la variable `$KinoFichier` conserve son chemin complet dans cette fenêtre. Le diagnostic exige les droits administrateur. Il mesure les en-têtes sur les cartes réseau pendant 82 secondes maximum, avec des filtres UDP sur l’IPv4 du portable et les ports 3074 et 28964. Attendre le signal du fixe avant **R**. Après la tentative, appuyer sur Entrée pour arrêter la mesure. Vérifier le rétablissement des filtres et la suppression des traces temporaires. Partager uniquement les compteurs.

**Laptop measurement.** Replace `Kino-Compteur.cmd` with `Kino-Trajet.ps1` to transfer the diagnostic. After verification, `$KinoFichier` holds the absolute path in that PowerShell window. The diagnostic requires administrator rights. It samples NIC headers for up to 82 seconds, filtering UDP by the laptop’s IPv4 address and ports 3074 and 28964. Wait until the host is ready before pressing **R**. Press Enter after the attempt. Check that the filters were restored and temporary files removed. Share only the counts.

Le transfert du compteur a été confirmé entre les deux PC. Le premier compteur effaçait le résultat quand le joueur revenait à la liste. La version corrigée, incluse dans le pack Debian v4, marque le résultat précédent comme historique. Une nouvelle recherche invalide ce résultat jusqu’à réception d’un bilan complet.

The laptop received the counter from the desktop. Returning to the list used to clear the display. The updated counter in the v4 private pack labels the previous result as historical and clears it when a new search starts.

#### Vérifier le fixe sans sélectionner une ligne « test »

Le sélecteur vérifie le profil LAN de l’hôte et demande ses paramètres au jeu. Cette vérification se fait hors de la liste de BO1. Elle ne modifie ni l’index de la ligne sélectionnée, ni le groupe, ni les droits d’entrée.

1. Lancer le fixe avec `Kino-Party.cmd`. Si BO1 a choisi la carte WSL au lieu du LAN, fermer le jeu puis utiliser la commande ci-dessous avec les deux IPv4 locales. Cette option nécessite PowerShell 7 et une validation Windows. La garde vérifie que WSL et Docker sont inactifs, suspend uniquement la carte virtuelle identifiée et la réactive après trois ouvertures LAN sur 3074 ou à l’expiration de la fenêtre de 150 secondes. Le lanceur vérifie ensuite la carte et son IPv4.
2. Sur le fixe, créer Kino et appuyer sur **F6**. Relever le nom du profil et le nom temporaire dans le lanceur. Garder l’hôte au menu et le portable dans le profil LAN du même pack. Le sélecteur exige deux machines distinctes sur le même LAN privé /24.
3. Générer le fichier `Choisir-Kino-….cmd` avec la deuxième commande. Copier ce seul fichier privé de `.lan-bridge-local` sur le portable. Il contient les adresses des deux PC et expire au bout de 30 minutes. Choisir **1**. Le portable vérifie la réponse `connectRes` du fixe sur 28964, puis demande une fiche `getinfo`. Aucun téléchargement ni tentative d’entrée.
4. Si **R** ne marche pas, taper `openmenu t5zr_refresh` dans la console du portable. Avec la synchronisation Debian, `Kino-Lire.cmd` permet de distinguer `ui_refresh_extra_input` (caractères en trop), `ui_refresh_requested` (script d’actualisation), `browser_listed` (serveurs et joueurs) et `browser_filtered` (entrées filtrées). Comparer les numéros de ligne avec le relevé précédent. Une sélection automatique ou un compteur positif ne suffit pas pour autoriser une entrée.

```powershell
python -B tools/lan_bridge/lan_menu/run.py --install --launch --party --wsl-start <IPv4-fixe> <IPv4-WSL>
python -B tools/lan_bridge/lan_menu/select_host.py <profil> <IPv4-fixe> <IPv4-portable>
```

Remplacer les paramètres entre chevrons. Pour une mesure de découverte sur un portable qui a accepté le test, ajouter à la deuxième commande une seule des options suivantes. Le nom est celui du lancement en cours. Les envois sont dirigés uniquement vers le port 28964 du portable.

| Option | Mesure |
| --- | --- |
| `--publish <nom>` | Trois annonces de découverte sans nombre de joueurs ni adresse de session. |
| `--solo-host <nom>` | Trois annonces quand l’hôte est seul, avec 1/4 et son adresse LAN sur 3074. |
| `--watch-info <nom>` | Sur un portable fraîchement relancé, envoyer une fiche à 1/4 puis répondre à deux demandes exactes `getinfo xxx` au plus pendant 60 secondes. |
| `--reply-once <nom>` | Sur ce même profil, rouvrir le port 28965 et attendre au plus 120 secondes. Envoyer une seule réponse si le jeu du portable la demande. |
| `--same-lan <nom>` | Même contrôle que `--watch-info` avec l’adresse LAN de l’hôte répétée dans les trois emplacements locaux. |

Les modes d’écoute réservent temporairement le port UDP 28965 du fixe. Ne pas les mélanger avec les deux premiers formats sur un même lancement du portable. Ces annonces de diagnostic ne contiennent ni identifiant ni clé de session. Ne jamais les utiliser comme preuve d’une session joignable.

**Pourquoi garder le même port ?** Dans le code PC examiné, la détection des doublons compare l’IPv4 sans le port. L’actualisation remet la latence à −1 et la liste exige une latence positive. Un ancien port fermé peut donc expliquer un filtrage malgré une nouvelle annonce. Sur un nouveau profil, le portable a bien envoyé une demande `getinfo xxx` au port 28965. Les trois envois de la première version étaient déjà partis. La nouvelle version réserve deux réponses aux demandes du portable.

**Premier sélecteur sur r5369.** Le fixe a utilisé son adresse LAN aux trois ouvertures et WSL a été réactivé. Le portable a reconnu le nom du fixe via `connectRes`. Lors de cet essai, la demande simple `getinfo` n’a donné aucune fiche native. Avec le premier format, le journal a indiqué un serveur et zéro joueur. Sans annonce, il a indiqué zéro serveur et une entrée filtrée. Les commandes de l’essai intermédiaire avaient un caractère en trop. Lors du contrôle de 60 secondes, le journal a montré zéro serveur et une entrée filtrée. Aucune demande exacte n’a atteint le port temporaire. Les lignes visibles indiquaient toujours `test`. Aucune entrée dans un salon LAN à 2/4 n’a été vérifiée.

**Contrôle sur le même port.** Sans redémarrage supplémentaire du portable, le mode `--reply-once` a reçu une demande du jeu et envoyé une réponse. Le navigateur a alors compté **un serveur et un joueur** au lieu de zéro serveur et une entrée filtrée. Le profil restait en source locale 0. Le texte des lignes visibles est resté `test`. Le nombre de joueurs provient de la fiche du sélecteur. Ce résultat valide la découverte dans ce test. Il ne prouve ni l’identité de la sélection à l’écran, ni l’admission.

**First selector on r5369.** The desktop used the LAN adapter for all three session bindings and the WSL adapter came back up. The laptop matched the desktop’s temporary name via `connectRes`. The plain `getinfo` request returned no native listing in this trial. The browser log counted one server and zero players during the first preview, then zero listed and one filtered without a preview. Extra input invalidated the intermediate refresh. The first 60-second run showed zero listed and one filtered. The UI showed only sample rows. Do not select them.

The PC code compares IPv4 addresses without ports when checking for duplicates. A refresh resets the ping value to −1 and listing requires a positive value. After restarting the laptop client, the game sent one `getinfo xxx` to the new discovery port. The first implementation had already used its three sends. The revised `--watch-info` mode sends one initial preview and reserves two replies. Use `--reply-once` on the same laptop profile to wait up to two minutes for a single request on the same port. Neither a native LAN join nor PlayStation compatibility has been confirmed.

With the same client still running, `--reply-once` received one native request on that port and sent one reply. The laptop browser changed from zero listed and one filtered to **one server and one player**. The UI still showed `test`. This confirms discovery for this run. The player count came from the preview. Neither the selected name nor admission can be inferred from that count.

**Entrée au salon, deux essais sur le menu v2.** Le portable a appelé `CL_ConnectParty` via la confirmation de `JoinServer` dans les deux cas. Le journal signale un délai de cinq secondes, une adresse de remplacement avec un port nul et `EXE_HOSTUNREACH`. Répéter l’adresse LAN de l’hôte dans les trois emplacements de la fiche n’a pas changé cette séquence. Aucune trace de `joinParty` ou d’acceptation sur l’hôte, aucune carte chargée. Les messages ne permettent pas d’établir quelle adresse a reçu un paquet, ni d’attribuer l’échec à une clé ou à un refus de l’hôte.

**Lobby entry, two v2 trials.** Both manual `JoinServer` confirmations reached `CL_ConnectParty` on the laptop. In both attempts the game logged a five-second warning, a timeout, a placeholder endpoint with port zero and `EXE_HOSTUNREACH`. Repeating the host LAN endpoint in all three local slots did not change the result. The host logged no `joinParty` or acceptance, and the map did not load. The error text alone cannot establish packet delivery or an explicit rejection.

**Contrôle v3 sur le portable.** F9 et F5 ont ouvert « Recherche locale » sans les lignes d’exemple. R a déclenché la recherche. Le fixe a répondu une fois et le journal a confirmé un serveur et un joueur. C a ouvert le dialogue sans tentative d’entrée. L’affichage du compteur dans la fenêtre de synchronisation reste à confirmer sur le portable. Le code d’affichage relu sur le fixe avec les mêmes données a produit les deux nombres attendus. Pour les relire à la demande, copier uniquement [Kino-Compteur.cmd](../tools/lan_bridge/lan_menu/Kino-Compteur.cmd) sur le portable et le lancer. Il lit le dernier profil en local sans connexion réseau ni export.

**Laptop v3 check.** F9 and F5 opened the guest screen without sample rows. R triggered discovery, the desktop replied once and the log counted one server and one player. C opened the dialog without a join attempt. The live counter in the sync window is unconfirmed on the laptop. The display routine returned the expected counts when tested against the same log on the desktop. The standalone `Kino-Compteur.cmd` reads only the most recent laptop profile, with no network request or export.

#### Synchroniser les journaux BO1 du portable avec le Debian

Le pack privé `Kino-Portable-Debian.zip` est lié à un seul Debian. Son adresse LAN et sa clé d’hôte publique viennent du profil SSH déjà vérifié sur le fixe. Garder ce pack hors des dépôts publics. Le ZIP local classique ne contient aucune fonction d’envoi.

**Essai sans envoi du journal.** À partir du pack privé v5, `Kino-Portable.cmd --local-only` crée le profil invité et lance BO1 sans démarrer la synchronisation. Consulter le compteur dans le jeu. Le lancement sans option conserve l’envoi intégral décrit ci-dessous. Le choix s’applique à cette exécution seulement.

**Local logs only.** In private pack v5 and later, run `Kino-Portable.cmd --local-only` to create the guest profile and launch BO1 without starting log sync. Check the browser count in the game. Starting the private launcher without this option still sends full game logs to the paired Debian server.

**Première utilisation**

1. Sur le portable, extraire le pack privé dans un nouveau dossier. Lancer `Kino-Associer.cmd` sans élévation de privilèges. Le client OpenSSH de Windows doit être disponible. Ce programme crée ou réutilise une clé réservée aux dépôts. Ne copier que la ligne publique affichée, qui commence par `ssh-ed25519` et finit par `kino-log-upload`. Laisser le fichier privé `id_ed25519` sur le portable.
2. Sur le fixe, ouvrir `Kino-Autoriser.cmd` et coller cette ligne une seule fois. La commande refuse de remplacer une autorisation différente. La clé du portable permet uniquement de déposer des journaux depuis le sous-réseau local. Le serveur impose une commande unique à cette clé, sans terminal interactif ni transfert de ports. Voir les [options de clés OpenSSH](https://man.openbsd.org/sshd.8#AUTHORIZED_KEYS_FILE_FORMAT).
3. Pour vérifier l’association avec l’ancien essai, lancer `Kino-Envoyer.cmd` sur le portable et choisir **2**. L’option **1** envoie le dernier test du nouveau menu. Le lanceur ne revient pas silencieusement à un profil antérieur si le dernier dossier est vide.

**À chaque test**

Sur le portable, lancer **Kino-Portable.cmd du pack Debian** et laisser sa fenêtre ouverte. Le lanceur ne lit que `mods/t5zr_party/console.log` du profil créé pour le processus en cours. Il vérifie les changements toutes les dix secondes environ et une dernière fois quand le jeu quitte. Chaque envoi transmet le journal intégral par SSH et attend la confirmation de son empreinte SHA-256. Le fichier du portable reste en place. En cas de coupure, le lanceur essaie de nouveau pendant le test. Après fermeture, utiliser `Kino-Envoyer.cmd` avant d’ouvrir un autre profil. Aucun service Windows ne tourne en arrière-plan après le test.

Sur le fixe, ouvrir **Kino-Lire.cmd**. Vérifier la date UTC et le type de profil pour éviter d’attribuer un ancien résultat au test actuel. Le lecteur analyse le dernier dépôt en mémoire et affiche les numéros de ligne et les catégories reconnues. Les commandes suivantes donnent la liste, le dernier essai de l’ancien profil ou le deuxième dépôt de la liste.

```powershell
python -B tools/lan_bridge/lan_menu/read_guest.py --list
python -B tools/lan_bridge/lan_menu/read_guest.py --legacy
python -B tools/lan_bridge/lan_menu/read_guest.py --index 2
python -B tools/lan_bridge/lan_menu/read_guest.py --latest-search
```

Le mode `--latest-search` limite le bilan à la dernière ouverture de liste ou actualisation du dernier dépôt. Un nouveau **R** ne reprend ni le compteur ni l’erreur précédente. Si le fichier se termine au milieu d’une ligne, attendre la synchronisation suivante. Un seul serveur avec un joueur confirme la découverte. Seule l’arrivée du deuxième joueur dans le salon confirme l’entrée.

Use `--latest-search` to show events since the most recent list opening or refresh in the latest upload. A new search clears earlier counts and errors from the report. Wait for the next upload if the file ends mid-line. Finding one server with one player confirms discovery. Check the lobby itself for the second player.

Les fichiers sur le Debian contiennent les lignes brutes, qui peuvent inclure des adresses et identifiants. Le dossier privé `~/kino-journal-v1/inbox` du compte de test est en mode 0700 et les fichiers en 0600. Un profil correspond à un fichier. Le récepteur n’accepte qu’une copie identique ou un prolongement du même journal, avec un maximum de 16 Mio par profil, 256 fichiers et 256 Mio au total. Il refuse les nouveaux dépôts au-delà des limites. Il ne supprime pas automatiquement les journaux existants.

**Maintenance sur le fixe.** Le profil `t5zr-debian` est requis. La commande `install` installe le récepteur sous le compte dédié. `pack` produit le ZIP privé si la destination est libre. `revoke` retire l’autorisation du portable en conservant les journaux et l’accès du fixe. Pour revenir au fonctionnement local, utiliser le ZIP classique.

```powershell
python -B tools/lan_bridge/lan_menu/setup_guest.py install
python -B tools/lan_bridge/lan_menu/setup_guest.py pack
```

Pour révoquer la clé uniquement en cas de besoin, exécuter `python -B tools/lan_bridge/lan_menu/setup_guest.py revoke`.

**English summary.** Run `Kino-Associer.cmd` on the laptop, then register only its public line on the desktop with `Kino-Autoriser.cmd`. The private package sends the current BO1 test log over SSH when it changes, checking roughly every ten seconds and once at game exit. Use `Kino-Envoyer.cmd` for a manual retry or the older profile. Run `Kino-Lire.cmd` on the desktop to inspect the latest event sequence. The server stores full, potentially sensitive logs until deliberately removed. Keep the private package and logs out of public repositories.

### Comparer les éditions PlayStation

La [fiche française de Sony](https://store.playstation.com/fr-fr/product/UP0002-PPSA34501_00-CODBO1GAME000001) propose les deux éditions. Le paquet annexe [PS5 PPSA34501](https://prosperopatches.com/PPSA34501) contient un `param.json` qui indique `01.009.000` et déclare `joinSession` comme action autorisée. Le paquet annexe [PS4 CUSA57547](https://www.orbispatches.com/CUSA57547) contient des métadonnées PSF avec `APP_VER` à `01.09`. Le numéro affiché dans Zombies, la version du paquet et le numéro de protocole LAN sont trois informations différentes.

Sur le client PC T5 examiné, la commande enregistrée sous le nom `JoinsessionInProgress` attend un nom d’ami. La déclaration PS5 ne donne ni format de datagramme, ni adresse LAN, ni correspondance avec cette commande PC. Les [invitations de la console](https://www.playstation.com/fr-fr/support/games/join-game/) et la sélection d’un salon dans Zombies doivent être testées séparément. La comparaison porte sur les métadonnées publiques, sans analyse du code exécutable PlayStation.

### Comparaison communautaire

[Plutonium documente les invitations T5 Zombies depuis le salon](https://plutonium.pw/docs/custom-games/#t5). [Sony indique la compatibilité PS4 et PS5 et exclut le multijoueur avec les autres plateformes](https://www.playstation.com/fr-fr/games/call-of-duty-black-ops/). Cette fiche ne décrit pas le protocole LAN Zombies.

Pour [MW2 Classics](https://www.reddit.com/r/MW2/comments/1x6rkxd/mw2_ps3xboxpc_crossplay_now_live/), l’auteur décrit un serveur dédié commun qui reçoit les données des joueurs. Transposer cette architecture à BO1 demanderait d’abord de démontrer que les deux clients acceptent le même hôte. Aucun essai T5 à ce jour ne montre la Play dans le groupe. Le critère reste trois joueurs visibles sur les trois écrans avant de tester le mod.

Les [notes de la mise à jour 1.05/1.005](https://mp1st.com/title-updates-and-patches/black-ops-1-update-1-05-1-005-fires-out-ps4-ps5) signalent une priorité aux hôtes PS5 en Zombies. Elles ne précisent pas la portée de cette règle en LAN. Un réglage de diffusion ne suffirait pas à établir une session commune.

### Comparer le salon privé via le Debian

Le PC reste hôte du jeu. Le Debian répond à la recherche et relaie les datagrammes de session intacts. Sur les deux trajets testés, la PS5 reçoit une première réponse de 38 octets. Ses six demandes suivantes reçoivent chacune une réponse de 15 octets classée `bad_security_id`. Déplacer la passerelle sur une autre machine du LAN n’a pas résolu le refus. Aucune entrée dans le groupe n’a été observée.

Un second essai sur le client **connecté** a isolé le réglage System Link. Le passage de `systemlink` à 1 a laissé les indicateurs `systemlinkparty` et `systemlinkpartyandhost` à 0 dans le salon existant. Après fermeture et recréation de la partie privée, les trois valeurs étaient à 1. Le relais Debian a alors observé les mêmes directions, tailles, types et statuts pour les quatorze messages de session. Le compteur est resté à 1/4. Les deux essais utilisaient une annonce de diagnostic sans référence de session commune. Ils ne permettent pas de conclure sur une annonce officielle, ni sur le fonctionnement des invitations pendant le test.

Le contrôle utilise un compte SSH ordinaire sur le Debian, Python 3.10 ou plus récent, et une clé d’hôte déjà vérifiée. Le PC, la PS5 et le Debian doivent avoir trois IPv4 distinctes dans le même sous-réseau privé. La connexion SSH part du PC hôte et va directement au Debian sans proxy. Le port UDP du jeu reste sur le LAN. Aucun service permanent n’est installé.

Pour une première installation, remplacer `pont-lan` par un alias SSH existant et utiliser un dossier neuf. Exécuter depuis PowerShell à la racine du projet. Si la création du dossier échoue, vérifier le dossier existant avant toute copie.

```powershell
$modules = 'analyze','compat','discovery','framed','kino','lobby','party_events','private_lobby','relay','route_preview'
$sources = $modules | ForEach-Object { ".\tools\lan_bridge\$_.py" }
ssh.exe -T -o StrictHostKeyChecking=yes pont-lan 'mkdir -m 700 t5zr-private-v1'
if ($LASTEXITCODE) { throw 'Installation interrompue avant la copie.' }
scp.exe -o StrictHostKeyChecking=yes @sources pont-lan:t5zr-private-v1/
if ($LASTEXITCODE) { throw 'Copie incomplète.' }
```

Le contrôle exige le salon privé connecté à 1/4. Remplacer l’adresse d’exemple. Pour un fichier de configuration SSH distinct, utiliser `-F` avec son chemin lors de la copie et `-SshConfig` avec son nom dans le dossier utilisateur `.ssh` lors du contrôle.

```powershell
& .\tools\Test-T5ZRPrivateKino.ps1 -ConfirmedKinoLobby -PS5 192.168.10.2/24 -Players 1 -RelaySession -Headers -LocalInterface -DebianHost pont-lan
```

Au signal, sélectionner `T5ZR-private` une seule fois. La passerelle limite les annonces à trois et le relais à 15 secondes ou 12 messages par sens. Windows vérifie le processus et les ports pendant le transfert. Le Debian vérifie les adresses de la connexion SSH et utilise uniquement le port de session du PC. Le bilan `ssh_relay` contient des catégories et des compteurs. Il ne contient pas le journal du PC.

### Salon privé et System Link sur le second client

Sur T5 Co-Op r5369, le [mode LAN de Plutonium](https://plutonium.pw/docs/game-features/command-line/lan/) et le réglage `systemlink` de BO1 sont distincts. Dans la fenêtre LAN, le salon privé standard affichait Kino à 1/4 avec `systemlink` à 0. Après sélection de System Link et recréation du groupe par la [commande du menu T5](https://github.com/plutoniummod/client-raw-assets/blob/7a6614b183c4b432ca9babcc045b554a4cbb710a/t5/ui/xboxlive.menu#L245-L255), `party_host`, `systemlinkparty` et `systemlinkpartyandhost` valaient tous 1. Le jeu maintenait aussi `onlinegame` à 1. L’ouverture du [menu privé](https://github.com/plutoniummod/client-raw-assets/blob/7a6614b183c4b432ca9babcc045b554a4cbb710a/t5/ui/xboxlive_privatelobby.menu#L109-L126) rétablissait le réglage de partie privée. Le menu System Link demandé séparément ne s’est pas affiché.

| Contrôle sur ce profil de test | Résultat observé |
|---|---|
| PS5 vers le port de session UDP 3075 | Une demande de 16 octets transmise. Aucun retour observé pendant 15 secondes. |
| PS5 vers le port de jeu UDP 28964 | Deux essais ont donné une réponse de 14 octets. Au deuxième, le contrôle du message complet a reconnu `disconnect`. Le relais a arrêté le transfert avant de renvoyer ce message à la PS5. |
| Demande T5 `connectReq` depuis une autre machine du LAN | Le port de jeu a renvoyé un `connectRes` de 75 octets. Aucun retour à `getinfo xxx` durant les deux secondes de contrôle. |
| Lecture locale de `connectRes` | Le jeu indique `frontend` et `zom` avec le groupe actif, après sa fermeture et avec le réglage System Link d’origine. Ce résultat ne permet pas de confirmer la présence du salon. |

La PS5 a signalé une session indisponible à chaque tentative. Le PC est resté à 1/4. Les essais ont utilisé une annonce de diagnostic sans données de session. Ils ne valident ni la création d’une session commune, ni son admission, ni le chargement de la carte. La lecture de [l’interface publique du SDK](https://github.com/plutoniummod/plutonium-sdk/blob/master/plutonium/v1/interface.hpp) n’a révélé aucune fonction de publication de session PlayStation.

Pour reproduire ce contrôle, le second client doit déjà être ouvert en mode LAN avec un profil distinct dans `.lan-bridge-local/kino_lan_test`, sans mod, sur les ports 28964 et 3075. Le nom du profil commence par `kino_lan_`. Vérifier le salon Kino à 1/4 dans la fenêtre LAN et adapter l’adresse de console. Ce contrôle court en ligne de commande s’arrête si les ports du client ou le journal ne correspondent pas. Choisir uniquement `T5ZR-LAN` sur la console.

```powershell
& .\tools\Test-T5ZRPrivateKino.ps1 -ConfirmedKinoLobby -PS5 192.168.10.2/24 -Players 1 -RelaySession -Headers -LocalInterface -LanProfile kino_lan_test
```

Le relais court cible par défaut le port de session du profil LAN. Ajouter `-LanGamePort` pour reproduire le contrôle du port de jeu. Le champ `lan_target` indique `session` ou `game`. Le statut `host_disconnect` exige une correspondance exacte du message de déconnexion.

Pour lire les réglages sans PS5, cette commande envoie une seule demande au client de test sur la boucle locale, sans rejoindre. Une réponse `frontend_zombies` désigne le menu. Elle ne permet jamais au relais de passer au transport de jeu.

```powershell
& .\tools\Test-T5ZRPrivateKino.ps1 -ReadLanSettings -LanProfile kino_lan_test
```

Le fichier [zrcheck.cfg](../tools/lan_bridge/zrcheck.cfg) contient uniquement sept lectures. Le placer dans le dossier `main` du profil isolé si le nom est libre. Lancer `exec zrcheck.cfg` dans le jeu pendant une mesure avec journal actif. Le diagnostic utilise le dernier bloc complet de la période. `systemlink_private_host` indique un groupe System Link avec `onlinegame` et `xblive_privatematch` à 1. `systemlink_online_host` désigne les mêmes indicateurs de groupe hors salon privé. `systemlink_host` nécessite aussi les trois indicateurs d’hôte avec `onlinegame` à 0. Aucun de ces libellés ne confirme qu’un autre joueur peut entrer.

Le bilan indique `repeated_pair` pour des échanges complets répétés à l’identique dans chaque sens. Après une première réponse, `unanswered_request` signale une dernière demande sans réponse observée à la fermeture du relais. En essai prolongé, `prefix_only` indique que les premiers messages suivent la référence et que le relais a seulement compté la suite. Un écart de sens, de taille, d’en-tête reconnu ou de répétition dans la partie observée donne `changed_exchange`. Seuls les deux écrans permettent de confirmer l’entrée. Le relais interrompt le transfert si la première réponse ne correspond pas au format observé.

Après la confirmation d’adresse, un message inattendu ne consomme plus la seule tentative autorisée. Le compteur `ignored_before_association` indique combien de messages du même pair ont été ignorés en attendant la demande attendue. Pendant le relais, les nouveaux contrôles d’adresse sont comptés à part dans `late_address_checks` et ne partent pas vers le jeu. Aucun de ces messages ne prolonge le délai. `peak_check_ms` mesure la plus longue vérification locale de l’hôte pendant le relais. Ce chiffre ne mesure pas la latence du réseau.

Une lecture locale des libellés de BO1 a permis de distinguer des diagnostics de version, d’adresse, de disponibilité du groupe et de place publique. Deux anciens journaux **du dédié** mentionnent une erreur de conversion d’adresse sur la boucle locale. Ces indices ont motivé le nouveau trajet. Ils n’établissent pas que le salon privé a rencontré cette erreur. Les modes directs et les relais avec `-Headers` classent les nouvelles lignes complètes du journal. Un résultat `no_writes` signifie qu’aucune nouvelle écriture n’a été observée. Le jeu peut ne pas consigner ces événements. Une ligne ne permet pas à elle seule d’identifier le joueur concerné.

Sans `-Headers`, le relais historique fournit les tailles et la raison de son arrêt. Avec cette option, il compare les messages successifs en mémoire et ne rapporte que les préfixes connus. La sortie ne contient ni contenu brut ni identifiant. Les délais incluent la vérification des ports par Windows.

Pour le contrôle à sens unique, omettre toutes les options après `-Players 1`. Une demande peut atteindre le client PC, son retour reste sur le PC.

[README](../README.md) · Conserver en local les profils, les journaux bruts, les captures et les sorties non anonymisées.

### Deux contrôles PC sans console

**Invitation par Amis.** Avec deux comptes connectés qui se suivent, ouvrir le salon privé sur le PC hôte puis exécuter `& .\tools\Test-T5ZRPrivateKino.ps1 -ObserveInvite`. Inviter le second joueur depuis le jeu après le signal. Ce contrôle relève les marqueurs de journal pendant 60 secondes et ne lance aucune invitation. L’option `-Seconds` accepte de 5 à 120 secondes.

Sur l’hôte, `invite_sent` indique que le jeu signale un envoi réussi. Sur le PC invité, `invite_received` indique la réception. Le client peut ensuite signaler `join_attempt` et `joined_lobby` sans écrire `invite_accepted`. Vérifier le passage à 2/4 sur les deux écrans avant de conclure à une entrée. Chaque marqueur apparaît une seule fois par bilan, même si le jeu le répète. Une ligne écrite en différé peut concerner un essai précédent. Le suivi du journal ne mesure pas les datagrammes.

Sur le PC invité, `address_pending` signale une adresse encore en attente au moment de son enregistrement. `secure_socket_wait` correspond à l’avertissement de cinq secondes du jeu. `secure_socket_timeout` indique que le jeu a déclaré la connexion expirée. Il faut des horodatages pour en connaître la durée réelle. `loopback_endpoint_reported` et `empty_endpoint_reported` décrivent le message d’erreur. `send_network_unreachable` indique que Windows a signalé un réseau inaccessible lors d’un envoi. Ces indices ne permettent pas d’attribuer l’échec au DNS ni à un refus d’identifiant de session.

#### Quand un seul PC peut héberger

En Zombies, les [invitations Plutonium](https://plutonium.pw/docs/custom-games/#t5) fonctionnent dès le salon. Si un seul sens fonctionne, avant de démarrer la carte, actualiser le panneau LAN et Amis sur le PC hôte. Le contrôle suivant donne le même diagnostic en lecture seule.

```powershell
& .\tools\Get-T5ZRHost.ps1 -CheckSessionAddress | Select-Object Port, SessionAddressMatches
```

Le port de jeu et le port de session sont distincts. Le contrôle compare la dernière adresse de session confirmée sur UDP 3074 dans le journal T5 à l’adresse LAN choisie par le panneau. `False` signale une adresse différente. Une valeur vide indique que les lignes ne permettent pas de conclure. `True` ne garantit pas l’admission.

Lors du contrôle sur deux PC en r5369, le fixe recevait les demandes directes sur le port de jeu alors que les invitations depuis ce même PC expiraient sur le portable. Dans le sens inverse, le fixe rejoignait le portable. T5 avait choisi une carte virtuelle WSL pour la session du fixe. Sur ce lancement, le jeu a ouvert le port 3074 trois fois. Rétablir la carte virtuelle après la première ouverture a reproduit le blocage. Lors de l’essai suivant, les trois ouvertures ont utilisé la carte du réseau de jeu. Une fois la carte virtuelle réactivée, l’invitation a abouti, le fixe a enregistré `member_accepted` et les deux écrans affichaient 2/4. Le nombre d’ouvertures peut varier selon le client.

Le panneau ne change aucune carte réseau. Pour reproduire ce contrôle, vérifier d’abord que l’interface en cause est virtuelle et inutilisée. Sa suspension coupe le réseau des applications qui en dépendent. Garder la carte de jeu et les interfaces de gestion à distance actives. Si une interface virtuelle a été suspendue pour le démarrage, la rétablir avant l’invitation puis actualiser le contrôle. Cet essai valide le salon PC à PC avant la manche. Il ne valide pas l’entrée d’une PlayStation.

**Connexion directe locale.** Pour tester la commande `connect` avec un seul compte, ouvrir le salon privé et lancer `& .\tools\Test-T5ZRLocalGuest.ps1 -LaunchGuest`. Le second client démarre en LAN sur un profil neuf. Le relais local vérifie les ports des deux processus avant de transmettre les demandes `connectReq` et la première éventuelle réponse `connectRes`. Il se ferme à la première réponse, après 15 secondes d’observation ou au plus tard 75 secondes après le lancement. Fermer ensuite le client LAN depuis son menu. Le [mode LAN](https://plutonium.pw/docs/game-features/command-line/lan/) n’utilise pas les services de compte. Ce contrôle ne peut donc pas valider une [invitation Plutonium](https://plutonium.pw/docs/custom-games/#t5).

### Contrôle de session à 0/4

Pour éviter de faire jouer le client PC, le laisser au menu. Sur PS5, rester hors de la liste LAN jusqu'au signal.

```powershell
& .\tools\Start-T5ZRLocalKino.ps1 -SessionCheck -PS5 192.168.10.2/24
```

Au signal, ouvrir la liste sur PS5 et sélectionner uniquement `T5ZR-local-test` dès son apparition. La fiche publie l’IPv4 privée du PC et un port UDP éphémère. Le PC confirme son adresse à la console. Le lanceur vérifie que le port 3074 ou 3075 appartient au serveur dédié, puis le diagnostic lui transmet localement une seule demande d'association intacte de 16 octets. Il ne transfère aucune réponse de ce contrôle à la PS5. La sortie indique la taille d'un éventuel retour ou un délai dépassé après deux secondes. L’essai s'arrête après 90 secondes sans recherche ou 40 secondes après la première recherche admise, dans la limite de 210 secondes de vie du serveur.

Pour comparer les états à 1/4, remplacer `-SessionCheck` par `-WaitingPlayerCheck` ou `-ActiveRoundCheck`. Rejoindre le dédié sur le PC avec la commande affichée. Dans le premier cas, confirmer seulement si Kino attend les joueurs. Le second mode déclenche volontairement une manche et demande de confirmer que le joueur peut se déplacer. Les scripts globaux de l’hôte peuvent se charger. Une interruption avant la recherche de la PS5 ne permet aucune conclusion sur l’admission en cours de manche.

### Visibilité à 1/4 et comparaison des trajets

```powershell
& .\tools\Start-T5ZRLocalKino.ps1 -ConsoleLan -PS5 192.168.10.2/24
```

1. Sur le PC, ouvrir la console T5 et saisir `connect 127.0.0.1:28963` au signal. Attendre la confirmation de 1/4.
2. PS5 hors de la liste, appuyer sur Entrée sur le PC. Au signal, ouvrir la liste LAN sur la PS5, l'actualiser deux fois et observer 15 secondes sans rejoindre. Quitter la liste avant de répondre sur le PC.
3. Si le salon apparaît, choisir `v` puis `f` pour terminer, ou lancer un second essai. `a` annonce l’IPv4 privée du PC et un port temporaire en réception seule. `r` ajoute une confirmation d'adresse pour la console. `j` teste l'ancienne hypothèse de connexion directe T5. Cette dernière ne s'est pas vérifiée sur PS5. Les valeurs de session de la console ne sont jamais réutilisées.

**Une manche peut démarrer sur le PC.** Pendant un essai prolongé, la manche 1 a commencé malgré `sp_minplayers 3`. Le serveur indiquait ensuite 1/4. Le journal montre des changements de niveau aux temps 5 min 56 s et 11 min 07 s. Il ne permet pas de dater précisément le départ de la manche ni de l’attribuer à la console. Le lanceur limite maintenant le serveur de campagne à 210 secondes, même si une question reste sans réponse. Ce délai réduit le risque, sans garantir que la partie ne démarrera pas. Un arrêt du serveur déconnecte le client de test. Utiliser `-SessionCheck` pour garder le PC au menu.

## Résultats de la découverte et de la sélection

Le Debian a utilisé `IP_PKTINFO` pour identifier la destination IPv4 des messages sur UDP 17476. Les trois contrôles indépendants ont mesuré une diffusion dirigée pour la recherche et la réponse de la PS5. À chaque essai, une recherche fraîche de la console a été rediffusée une fois après confirmation manuelle. Les réponses faisaient 267 octets et sont arrivées après 144, 59 et 62 ms.

Les [observations sur BO2](https://github.com/Arturox4/bo2-ps5-crossplay-research/blob/main/docs/FINDINGS.md#41-game-discovery) ont orienté l'essai de diffusion, puis celui de l'adresse du relais. Les mesures suivantes ont été réalisées sur BO1. Les en-têtes diffèrent entre les deux jeux.

| Fiche diffusée à 1/4 | Résultat sur PS5 |
|---|---|
| 135 octets, version 3141, réponse immédiate puis 100 ms | Liste vide dans les deux essais. Le Debian a reçu les six annonces. |
| 135 octets, découverte 3145, délai 100 ms | Liste vide. Trois annonces reçues sur le Debian. |
| 137 octets, découverte 3145, délai 100 ms, somme de contrôle | Salon visible, photo à 1/4. Aucune commande directe T5 sur 17476 après sélection. |
| 199 octets, même fiche avec adresse du relais | Salon visible. Le PC a compté 23 datagrammes sur son port temporaire lors du premier essai. Le premier faisait 29 octets et provenait du port 3074. |

La recherche et la réponse portent deux octets de contrôle après leur contenu. La somme couvre les octets à partir des quatre `ff`, à l'exclusion des deux octets de direction et du contrôle lui-même. Elle reprend la somme en complément à un décrite par la [RFC 1071](https://www.rfc-editor.org/rfc/rfc1071), avec une particularité mesurée sur la fiche native de longueur impaire. Le dernier octet isolé occupe la partie basse du dernier mot. Le zéro d'alignement ne part pas sur le réseau. Les 68 recherches historiques étaient identiques et représentent un seul exemple distinct. Le premier essai visible a changé uniquement cette terminaison par rapport à la fiche 3145 de 135 octets. Lors du contrôle ultérieur avec la somme correcte, la console a ignoré les trois annonces en 3141.

Le serveur reste en 3141. Seule la découverte côté console utilise 3145. La passerelle construit `hostaddr` avec sa propre adresse LAN et le port réellement lié. Elle ne crée ni `secid`, ni `seckey`, ni identité de joueur. Sur 1/4 puis 0/4, le PC a reçu deux demandes d'adresse de 29 octets. Une confirmation de l'adresse vérifiée a été suivie de six datagrammes, dont un premier de 16 octets correspondant à une demande d’association. Le journal T5 a confirmé le port Demonware 3075 du serveur de test à 0/4. La demande transmise sur la boucle locale y est restée sans réponse pendant deux secondes. Ce résultat n'identifie pas la cause du silence. Aucun échange de jeu entre les deux plateformes ni aucune reprise de sauvegarde sur console n'ont été validés.

Le contrôle inverse Linux est facultatif. Lancer `python3 -B tools/lan_bridge/native_route.py --ps5 192.168.10.2/24` sur le Debian, ouvrir et actualiser la liste sur PS5, puis créer un salon LAN Kino vide. Une fois à 1/4, saisir `o` sur le Debian pour rediffuser une seule recherche sur le LAN. Toute autre réponse annule l'envoi. La sortie conserve les catégories de destination, les tailles, les noms de champs connus et le résultat du contrôle d'erreurs. Elle exclut les adresses et les valeurs de session.

## Campagne guidée sur le PC hôte

Le mode historique `-Campaign` reproduit les cinq premiers essais pour comparaison. Il utilise un profil temporaire distinct et fonctionne sans Debian. Il conserve le protocole 3141. Pour reproduire le salon visible, utiliser les commandes en début de document.

### Premières mesures du 22 décembre 2026 avant correction

Les deux premières écoutes de dix secondes ont manqué les recherches. Pendant une écoute commune de 95 secondes, le PC en Wi-Fi et le Debian ont chacun reçu 12 datagrammes de 20 octets provenant de la PS5 sur UDP 17476. Une fois la durée ajustée, le témoin silencieux a reconnu quatre recherches. La liste était vide avant le premier envoi.

| Réponse du PC à 1/4 | Octets | Annonces envoyées | Écran PS5 |
|---|---:|---:|---|
| `framed_public` | 135 | 3 | Liste vide |
| `direct_public` | 132 | 2 | Liste vide |
| `direct_t5` | 133 | 3 | Liste vide |
| `framed_t5` | 136 | 3 | Liste vide |
| `framed_full` | 164 | 3 | Liste vide |

Le PC a envoyé 14 annonces. Il n'a reçu aucune demande directe de connexion pendant les cinq fenêtres d'observation. Le compteur reflète les envois UDP après vérification de la fiche du serveur. Il ne confirme pas que la PS5 les a reçues ou acceptées.

Pour le contrôle inverse, le PC a rediffusé une seule fois une nouvelle recherche de la console. Le salon Kino hébergé par la PS5 à 1/4 a répondu avec 267 octets en protocole 3145. L'ordre des champs publics de la réponse correspond à celui de la traduction. Le champ `hw` et les trois champs de session `secid`, `seckey` et `hostaddr` étaient présents. Le bilan ne contient aucune de leurs valeurs. Cette mesure confirme un échange entre les deux machines avec une requête diffusée. Elle ne démontre pas la livraison en sens inverse d'une annonce adressée directement à la PS5. La version, les champs de session et le trajet retour restent à départager.

**Contrôle PC via le relais.** Le serveur vide a répondu à `connectReq` avec la forme `quoted_test_host` reconnue après correction. Le client Plutonium est passé par le port temporaire du relais et a chargé Kino jusqu'à l'écran d'attente. Le serveur a atteint 1/4. Sur les 120 secondes du contrôle, le relais a compté 7 528 datagrammes côté client et 1 742 côté serveur pendant la phase de transport, avec 19 relevés d'occupation sans erreur. Aucune manche n'a démarré. Ce contrôle valide la connexion locale T5 vers T5 à travers le relais. L'entrée d'une console reste à démontrer.

### Avant la prochaine session

La simulation et l'aperçu du lanceur ne démarrent aucun jeu et n'ouvrent aucun port.

```powershell
python -B tools/lan_bridge/campaign.py --demo
& .\tools\Start-T5ZRLocalKino.ps1 -Campaign -Check
```

### Contrôle PC seul

Sur Windows, utiliser PowerShell 7 et Python 3.10 ou plus récent. Ouvrir T5 Zombies normalement, sans charger le mod de menu. Garder la sauvegarde habituelle à l'écart de cet essai. Les scripts de l'hôte peuvent se charger même avec un profil temporaire.

```powershell
& .\tools\Start-T5ZRLocalKino.ps1 -Campaign
```

Le programme vérifie le journal T5, la fiche Kino, les formes `getinfo` et `2getinfo`, puis la première réponse à `connectReq`. Il conserve seulement des tailles et des catégories. Choisir `r` pour faire passer le client PC par le relais local, `d` pour le contrôle direct ou `f` pour finir au diagnostic du serveur. Saisir dans la console du jeu la commande `connect` affichée. Le relais local attend le client sur son port source 28960. Si `same_ip_other_port` augmente, le client utilise peut-être un autre port.

### Comparaison avec la PS5

Remplacer l'adresse d'exemple par l'IPv4 et le préfixe actuels de la PS5. Le lanceur redémarre un serveur dédié isolé. Le réglage [`sp_minplayers`](https://plutonium.pw/docs/game-features/dvar/sp-minplayers/) demande trois joueurs avant le démarrage de la manche. L'objectif est de mesurer l'arrivée éventuelle d'un deuxième joueur. Les essais de partie avec le seuil 2 restent séparés.

```powershell
& .\tools\Start-T5ZRLocalKino.ps1 -Campaign -PS5 192.168.10.2/24
```

1. Connecter le client PC directement au port 28963 au signal. La campagne attend 1/4 sur Kino, puis recommence les contrôles du serveur occupé.
2. Sur PS5, quitter la liste LAN avant chaque essai. Appuyer sur Entrée sur le PC, attendre le signal, ouvrir la liste sur la console et l'actualiser deux fois sans rejoindre.
3. Le témoin silencieux s'arrête après quatre recherches reconnues ou 45 secondes. Si `T5ZR-local-test` apparaît déjà, la comparaison s'arrête pour éviter d'attribuer une entrée en cache à la prochaine annonce.
4. Pour chaque variante, le PC attend la première recherche valide pendant 45 secondes au maximum. Cette première recherche ouvre une fenêtre de 15 secondes. Les actualisations suivantes ne la prolongent pas. Espacer les deux actualisations de deux secondes. Le PC revalide sa fiche avant chaque réponse et en envoie au plus trois, à raison d'une par seconde. Déclarer ce que montre l'écran avec `v` (visible), `n` (absent), `e` (erreur) ou `i` (incertain). En l'absence de mesure, un nouvel essai est proposé. Une erreur à l'écran reste distincte d'une liste vide.

| Variante | En-tête | Champs de l'annonce | Octets en simulation |
|---|---|---|---:|
| `framed_public` | Console | Traduction publique déjà essayée une fois à 1/4 | 135 |
| `direct_public` | PC | Même traduction publique | 132 |
| `direct_t5` | PC | Réponse T5 intacte | 133 |
| `framed_t5` | Console | Champs T5 intacts, sans protocole dans la fiche | 136 |
| `framed_full` | Console | Traduction publique et champs PC `game`, `pswrd`, `voice`, `pure` | 164 |

Les quatre premières variantes séparent l'effet de l'en-tête et celui des champs. La cinquième vérifie si retirer les autres champs PC change le résultat. Cette comparaison ne permet pas de trancher si la console exige une version ou une session native.

**Si le salon apparaît**, le programme suspend la comparaison. `f` termine l'essai. Seul `j` autorise ensuite le relais des échanges de jeu avec la console désignée pendant 120 secondes au maximum. Quitter la liste avant de choisir `j`, puis rouvrir au signal et sélectionner le salon. Une recherche neuve est obligatoire. Le programme utilise le format qui vient d'être signalé visible. L'écran, la première réponse T5 et les relevés d'occupation sont consignés séparément. Une occupation de 2/4 ne démontre ni l'identité du second joueur ni une partie synchronisée.

**Si aucune variante ne passe**, Entrée termine la campagne. Le contrôle inverse facultatif se choisit avec `r`. Après deux recherches identiques de la console, créer sur PS5 un salon LAN Kino à 1/4. Seul `o` autorise la diffusion unique sur le sous-réseau privé de la recherche réelle de 20 octets, visible par les autres appareils du LAN. Le contrôle accepte les préfixes /24 à /30, expire après 90 secondes et ne lit que la réponse du pair sélectionné. La PS5 n'est hôte que pour ce témoin. Aucune valeur de sa session n'est transférée à T5.

### Bilan et confidentialité

Aux questions, `q` termine l'essai. Le lanceur arrête son serveur temporaire et déconnecte les clients. Chaque campagne crée un fichier `.lan-bridge-local/t5zr_loop_…/bilan-kino.json` sans écraser un bilan précédent. Ce fichier contient des choix fermés, des compteurs et des résultats techniques. Les noms, adresses, chemins, messages bruts et valeurs de session sont exclus. Les journaux du jeu, le dossier du profil, l'historique PowerShell et les captures JSONL restent privés. Pour partager un résultat, choisir uniquement `bilan-kino.json`.

| Résultat | Ce qu'on peut en conclure |
|---|---|
| `all_empty` | Les cinq annonces ont été envoyées et l'écran les a toutes signalées absentes. Une exigence native reste possible. |
| `inconclusive` ou `visible_without_reply` | La mesure ou le témoin ne suffit pas pour attribuer un résultat à un format. |
| `visible_only` | Un salon a été signalé visible. L'entrée reste à vérifier. |
| `no_direct_transport` | Lire `direct_requests`, `unknown_framed_messages`, `request_without_recent_listing`, `unexpected_replies` et `stop`. Une demande PS5 inconnue peut différer de celle de T5. |
| `two_seats_observed` | Vérifier le résultat sur les deux écrans. Le pic pendant le transport et l'occupation finale sont conservés séparément. |

## Ce que la passerelle sait traduire

Le 21 décembre 2026, le PC a reçu en direct une demande de découverte Zombies de la PS5 sur UDP 17476. Le serveur dédié [T5 en LAN](https://plutonium.pw/docs/game-features/command-line/dedicated/) du même PC a fourni une fiche Kino. Le diagnostic a répondu une fois à la console par essai. Le client Plutonium connecté et le serveur dédié sont deux processus distincts. Seul le serveur dédié a fourni cette fiche.

| Mesure | Résultat |
|---|---|
| Client T5 r5369, [commande `connect`](https://plutonium.pw/docs/game-features/command/connect/) vers un port temporaire du PC | Une commande `connectReq` de 14 octets depuis UDP 28960. Le salon privé n'a pas répondu à cette demande depuis la boucle locale ni depuis Debian. |
| Serveur dédié du PC, UDP 28963 sur la boucle locale | `connectReq` a obtenu `connectRes`. Sur le profil sans mod de menu, la réponse faisait 82 octets. L'essai s'est arrêté avant toute connexion. |
| Recherche de référence de la PS5, test hors réseau sur ce serveur depuis UDP 17476 | La trame de 20 octets a reçu `disconnect`. Les 16 octets contenant les quatre `ff` et `2getinfo xxx` sont restés sans réponse. Les 15 octets contenant les quatre `ff` et `getinfo xxx` ont obtenu une fiche `infoResponse` de 133 octets. |
| Réglage `systemlink` actif, `onlinegame` à zéro dans le journal d'un essai séparé | Même protocole 3141 et même taille de fiche pour `getinfo xxx`. Aucune réponse à la forme de 16 octets. |
| Contrôle avec salon Kino vide hébergé brièvement sur PS5 | Deux diffusions ponctuelles autorisées depuis le PC, chacune avec une nouvelle recherche de la console, ont obtenu deux fiches de 267 octets. Le second contrôle a permis de relever le protocole 3145. |
| PC hôte, première recherche réelle | La réponse T5 de 133 octets transmise intacte n'a donné aucun salon visible. |
| PC hôte, nouvelle recherche réelle | La réponse traduite de 135 octets a été envoyée une fois sur UDP 17476. Liste toujours vide sur la PS5. |
| PC hôte avec le client T5 présent | Après `connect 127.0.0.1:28963`, le PC a affiché « En attente d'autres joueurs » sur Kino. Seul le nombre de clients a changé dans la fiche T5, de 0 à 1. La passerelle a envoyé une nouvelle réponse traduite de 135 octets à 1/4. Liste toujours vide. |

La fiche native de la console commence par `04 00`, quatre `ff`, `infoResponse`, un saut de ligne et un antislash. La fiche PC commence directement par les quatre `ff` et présente sa première clé sans antislash. Les deux indiquent `zombie_theater`, `zom` et quatre places. La PS5 inclut également `challenge`, `protocol`, `hw`, `secid`, `seckey` et `hostaddr`. Le protocole PC 3141 provient du journal du serveur. Il est absent de sa fiche. Les valeurs privées de la session PS5 n'ont pas été conservées.

Le code reprend la structure publique observée, le libellé de recherche `xxx`, la version réelle du PC, son nom de test, la carte, le nombre de joueurs, la capacité et le mode. Il ne fabrique aucune donnée de session. L'envoi UDP ne prouve ni la réception ni l'acceptation par le jeu. La différence de versions, le format et les champs absents restent des explications possibles. Aucune ne peut être isolée à partir du seul écran vide.

### Comparer 3141 et 3145 hors ligne

Le simulateur fonctionne avec Python 3.10+ depuis la racine du dépôt ou du ZIP. Il n'ouvre aucun port et ne lance aucun jeu.

```bash
python -B tools/lan_bridge/session.py --demo
```

Le rapport `input: synthetic` utilise deux exemples à 1/4. Les valeurs de session de l'exemple PS5 sont fictives. Les tailles de 15 et 135 octets correspondent à la requête adressée à T5 et à la réponse publique traduite. La simulation ne reproduit pas les 267 octets natifs.

Le bloc `hypothetical_direct_t5_request` teste séparément une sélection 12 secondes après l'annonce, avec les commandes directes de T5 et une réponse fictive. Même si ce scénario atteint `transport`, aucune PS5 n'a envoyé ces commandes dans les essais réels. Le lecteur de traces compte également les demandes directes dans les 30 secondes suivant une annonce et les réponses associées dans les deux secondes, sur les mêmes adresses et ports. Il ne restitue aucun argument privé de ces messages.

| Fiche Kino | Protocole et source | Champs de la fiche PS5 sans valeur disponible |
|---|---|---|
| Réponse directe du serveur T5 | 3141 lu dans son journal, inconnu sans journal | `challenge`, `protocol`, `hw`, `secid`, `seckey`, `hostaddr` |
| Annonce traduite du PC | 3141 dans le message | `hw`, `secid`, `seckey`, `hostaddr` |
| Témoin avec hôte PS5 | 3145 dans le message | Aucun des champs recensés |

La passerelle vérifie la provenance du numéro. Un journal contradictoire ou une version différente de 3141 interdit l'envoi du profil T5 de test. Le champ `hw` est distinct des trois champs de session. Pour ces derniers, le rapport distingue clé absente, valeur vide et valeur présente. `present_unverified` signifie que les trois valeurs sont non vides. Leur contenu et leur validité restent inconnus. Le traducteur ne les recopie pas.

Pour lire une capture JSONL privée existante de `capture.py`, remplacer les adresses et le chemin par ceux de l'essai. Ajouter `--reference runs/temoin-ps5.jsonl` si une autre capture contient le contrôle en sens inverse, avec les mêmes appareils et la PS5 comme hôte.

```bash
python -B tools/lan_bridge/session.py --trace runs/essai-pc.jsonl --ps5 192.168.1.10/24 --pc 192.168.1.20
```

Chaque fichier doit couvrir une mesure terminée normalement (`duration`), avec ses hôtes déclarés, des heures ordonnées et un bilan cohérent. Sur UDP 17476, le lecteur associe une fiche à la recherche la plus récente dans le même fichier, dans la limite de deux secondes. Ce délai sert au diagnostic. Le libellé `xxx` est constant et ne permet pas d'identifier une recherche de façon unique. Une nouvelle recherche invalide la fiche précédente. Une réponse directe tardive ou sans demande correspondante compte comme `unpaired`.

Pour une réponse diffusée sur le réseau, le lecteur exige une recherche récente de l’autre appareil et les deux sommes de contrôle valides. Il retire le contrôle de la réponse avant d’en lire les champs. Une diffusion sans recherche vérifiée est ignorée. La valeur `reception_confirmed: false` rappelle que l’observateur ne peut pas confirmer la réception par la console.

Quand une fiche manque, `comparison` reste à `null`. Les anciennes captures de diffusion seules ne peuvent pas montrer la réponse directe du PC à la console. Même avec un filtre plus large, un Debian connecté à un commutateur peut ne pas voir ces réponses. Le rapport de `session.py` omet noms, adresses, empreintes et données privées. Les fichiers JSONL originaux contiennent toujours les paquets bruts et doivent rester privés.

### Refaire le diagnostic PC

Depuis le dépôt ou le ZIP extrait sur Windows, avec PowerShell 7, Python 3.10+ et les jeux déjà installés, utiliser d'abord le contrôle local. `-Check` affiche les paramètres sans lancer de programme. Les deux premières commandes ne sollicitent pas la PS5.

```powershell
& .\tools\Start-T5ZRLocalKino.ps1 -Check
& .\tools\Start-T5ZRLocalKino.ps1
```

Le lanceur utilise un nouveau dossier sous `.lan-bridge-local`, attend Kino sur `127.0.0.1:28963` et arrête son propre processus dans un bloc `finally`. Il vérifie le port avant et après le lancement. T5 a aussi ouvert un port secondaire sur toutes les interfaces, UDP 3075 pendant les essais. Le lanceur signale ces ports. Il ne modifie aucun pare-feu. Les journaux du serveur sont privés. Malgré `fs_game` vide, T5 a chargé les deux GSC de l'hôte. Les 450 champs de sauvegarde des deux profils habituels étaient inchangés après les essais.

Pour un essai coordonné, remplacer l'adresse par celle de la PS5 et attendre le signal avant de rechercher une partie.

```powershell
& .\tools\Start-T5ZRLocalKino.ps1 -PS5 192.168.1.10/24 -SendOnce
```

Ajouter `-WaitForPlayer` pour faire le contrôle à 1/4. Lancer d'abord le client T5 Zombies. Quand le script le demande, utiliser `connect 127.0.0.1:28963` dans la console du jeu. Le serveur attend 90 secondes au plus pour que le client soit compté. Le lancement de la manche demande deux joueurs. L'arrêt du serveur de test peut provoquer un message de déconnexion sur le PC.

Pendant 60 secondes au maximum, `kino.py` accepte seulement le format de recherche connu de l'IP indiquée depuis UDP 17476. Il interroge à nouveau le serveur et exige en moins de deux secondes une fiche identique à celle du contrôle à 0/4 ou 1/4. Une seule fiche publique peut partir. `public_listing_sent` atteste de l'envoi uniquement. Par défaut, le programme ferme aussitôt le port. Il ne rediffuse jamais une recherche enregistrée.

L'option expérimentale `-ObserveFollowup` avec `-SendOnce` garde ce même port en écoute pendant deux secondes au plus après l'envoi, dans la limite de 32 datagrammes reçus. Seuls ceux de l'adresse et du port attendus alimentent les compteurs. `repeat_search` indique une nouvelle recherche, `direct_disconnect` et `direct_connect_request` indiquent la forme directe exacte de ces commandes et `other` regroupe le reste. Le diagnostic ne répond à aucun de ces messages et n'enregistre aucun contenu. Un compteur vide ne prouve pas un rejet. Cette option a été testée avec des messages simulés uniquement.

**Étape encore manquante** — Il faut que le PC puisse annoncer une session LAN compatible et que le moteur accepte une entrée PS5. Aucune interface prise en charge n'a été identifiée pour le faire sur ce couple de versions. Le relais Debian général conserve les messages octet par octet. Il ne fournit pas cette négociation. Remplacer le numéro de version affiché ne rendrait pas les moteurs compatibles.

### Tester le trajet vers le serveur Kino

**Le relais local a été testé en jeu dans la campagne sur PC.** L'entrée d'une PS5 par la fenêtre LAN reste à vérifier. Les deux commandes individuelles ci-dessous utilisent le PC qui héberge le serveur dédié, indépendamment du relais Debian. Elles gardent le serveur temporaire disponible jusqu'à 120 secondes à partir de l'ouverture du port de test. Le lanceur arrête ce serveur à la fin, ce qui déconnecte les joueurs. Une deuxième arrivée peut démarrer la manche avec ces commandes individuelles. Réserver ces modes à un profil de test.

**Contrôle PC seul.** Pour un prochain essai, démarrer le client T5 Zombies, puis le lanceur avec `-LocalJoinControl`. Le serveur doit encore être vide. Ajouter `-Check` pour prévisualiser les paramètres sans démarrer le serveur.

```powershell
& .\tools\Start-T5ZRLocalKino.ps1 -LocalJoinControl
```

Le programme affiche la commande `connect 127.0.0.1:PORT` avec un port temporaire. Utiliser cette commande dans T5. Une connexion directe à 28963 contournerait le trajet étudié. La passerelle attend le client local sur son port source 28960 et conserve une seule socket vers le serveur sur 28963. Ces ports ont été relevés lors d'essais distincts. La passerelle de contrôle écoute uniquement sur la boucle locale.

**Fenêtre LAN.** Ce second mode attend d'abord que le client PC se connecte directement au serveur sur 28963 et que celui-ci confirme 1/4. L'adresse ci-dessous est un exemple. Une fois la fenêtre ouverte, seule la console désignée sur UDP 17476 peut demander une annonce. La passerelle interroge le serveur à chaque actualisation admise. Elle conserve le protocole 3141 et les mêmes champs publics que lors de l'essai à liste vide.

```powershell
& .\tools\Start-T5ZRLocalKino.ps1 -PS5 192.168.1.10/24 -LobbyWindow
```

Si une demande directe `connectReq` au format T5 arrive dans les 30 secondes suivant une annonce, la passerelle vérifie à nouveau la fiche de l'hôte et son occupation. Un changement de profil ou un délai de deux secondes sans réponse arrête l'essai. Les trames console inconnues restent sans réponse avant la négociation. La passerelle ne crée aucune donnée de session 3145.

| Indice dans `trial` | Interprétation |
|---|---|
| `counts.listings` | Nombre d'annonces émises. Seul l'écran de la PS5 confirme qu'elles sont visibles. |
| `counts.unknown_framed_messages` | Messages au préfixe console non reconnu par le traducteur. Leur fonction reste inconnue. |
| `counts.direct_requests` | Demandes directes T5 admissibles. Une arrivée au salon reste à vérifier. |
| `settings_timeout`, `unverified_settings` ou `settings_mismatch` | Réponse absente, format non reconnu ou paire carte/mode différente de celle attendue. Aucune ouverture du transport. |
| `phase: transport` | La première réponse a satisfait le contrôle expérimental de la carte et du mode. Les messages suivants empruntent la même route sans traduction. |
| `occupancy.peak_observed` | Occupation maximale relevée sur le même profil, toutes les cinq secondes pendant le transport. Une socket locale séparée interroge le serveur. Un changement de profil ou une erreur arrête les relevés. |
| `clients_at_end` | Dernier relevé après le transport. La valeur JSON `null` indique une mesure indisponible. Un passage à 2/4 ne précise ni l'identité du second joueur ni la synchronisation de la manche. |

Le [lecteur de réponse d'un projet BO2](https://github.com/Alextechgamer/bo2-ios/blob/7c49ad3c824396f7856828dcea3cea029795da7d/ios/PlutoniumLAN.cpp#L169-L173) a inspiré le contrôle des deux premiers arguments de `connectRes`. Sur le serveur T5 à 1/4, un argument vide et le nom du serveur précèdent la carte et le mode. Le 22 décembre, le diagnostic a vérifié le préfixe `"" "T5ZR-local-test" "zombie_theater" "zom"` dans une réponse de 82 octets. La passerelle reconnaît cette forme précise sous le nom `quoted_test_host`. Les arguments suivants restent opaques. Le contrôle accepte toujours `zombie_theater` puis `zom` en tête, avec ou sans guillemets. Un ordre inversé bloque le transfert. Ce test local ne démontre pas que la PS5 envoie une demande de connexion identique à [celle de Plutonium](https://plutonium.pw/docs/game-features/command/connect/).

La fenêtre limite les annonces à une par seconde, 60 au total. Elle s'arrête au plus tard après 120 secondes et interrompt le trafic au-delà de 250 datagrammes par intervalle d'une seconde, 20 000 datagrammes ou 32 Mio. Elle ne conserve aucun paquet sur disque. Le serveur du jeu peut toujours écrire ses propres journaux. Le mode ponctuel `-SendOnce` garde son fonctionnement antérieur.

## Jouer avec les scripts du seul hôte

Tester les invitations dans le salon privé connecté avant le départ de la manche. Pour valider le mod, il faudra ensuite charger Kino et tenir une manche avec le PC et la PS5. T5ZR ne crée ni invitation PSN ni identité de joueur. Il intervient après l'entrée en partie.

Pour le test entre PC, laisser les scripts de reprise et de bonus sur l'hôte dans `scripts/sp/zom`. Conserver le profil standard sans charger de menu via **Mods**. Sur r5369, le prototype `t5zr_lan` a été reconnu dans la liste des mods, mais le jeu a signalé un échec du chargement de `ui/mod.txt` et les boutons étaient absents. Le journal a aussi listé un fichier requis pour le téléchargement du mod. Ce prototype a été écarté. La [commande de connexion Plutonium](https://plutonium.pw/docs/game-features/command/connect/) peut entraîner un téléchargement lorsqu'un serveur exige un mod ou une carte.

### Panneau LAN + Amis sur Windows

1. Démarrer T5 Zombies normalement et ouvrir **En ligne → Partie privée**. Pour un ami distant, utiliser **Amis** dans ce salon.
2. Sur le PC hôte, ouvrir `LAN-Amis.cmd` à la racine du dépôt ou de la nouvelle archive extraite, avec PowerShell 7 installé. Cette fenêtre indépendante vérifie le processus T5 Co-Op, son port UDP et l'adresse privée de la carte réseau. Sur le profil standard, elle indique la carte, la manche et le nombre de places déjà enregistrées sur disque. Ces places incluent les absents. Un démarrage de partie neuve peut remplacer cette sauvegarde.
3. Pour un autre PC sur le même réseau, déplier **Commande LAN pour un autre PC** et cliquer sur **Copier**. Le joueur invité peut l'essayer dans la console de T5. Vérifier séparément l'arrivée au salon et le chargement de la carte. La PS5 utilise les [essais du salon privé](#salon-privé-avant-la-manche). Au démarrage, le panneau n’envoie aucune annonce et ne génère aucune invitation.
4. Après un changement de réseau, de profil ou de session, cliquer sur **Actualiser**. Si plusieurs interfaces sont actives, exécuter `pwsh -STA -File .\tools\Show-T5ZRHost.ps1 -HostAddress 192.168.1.20` depuis le dépôt avec l'adresse réelle du PC. Pour un rapport texte, ajouter `-Check`.

### Conditions pour bénéficier de T5ZR

- **Bonus** — L'hôte ajuste le plafond de bonus aléatoires de la manche pour le groupe. Il ne garantit pas de tirage individuel. Un bonus temporaire actif ne revient pas après reprise.
- **Équipement et scores** — Le moteur doit reconnaître chaque joueur avec un `GetGuid()` unique, stable entre sessions. Les quatre places incluent les joueurs absents. Un nouvel invité avec un identifiant valide peut occuper une place libre à la prochaine sauvegarde de manche. Il ne reçoit pas les armes d'un autre joueur.
- **Validation** — Une fois la partie de base jouable sur les deux appareils, adapter les essais coopératifs du projet de sauvegarde T5 Zombies Resume, dans son propre guide `docs/testing-v8.md`. Vérifier les deux écrans et la synchronisation en jeu.

## Essai synchronisé du 21 décembre 2026 avec le PC comme hôte

Sur le PC, le salon privé en ligne affichait Kino et un joueur sur quatre. T5 Co-Op r5369 utilisait le profil standard, sans menu chargé via Mods. Le processus possédait les ports UDP 28960 (`net_port`) et 3074. Aucune manche n'a été lancée pendant cet essai.

| Écran PS5 | Durée | Messages de recherche reçus par le Debian sur UDP 17476 |
|---|---:|---:|
| BO1 fermé | 30 s | 0 |
| Menu Zombies hors LAN | 30 s | 0 |
| Première recherche LAN | 30 s | 8 |
| Retour au menu Zombies hors LAN | 30 s | 0 |
| Deuxième recherche LAN | 30 s | 6 |

Les 14 messages de 20 octets étaient identiques, y compris les deux derniers octets. Aucun autre contenu de la PS5 n'est apparu sur ce port pendant les cinq intervalles. L'association entre la recherche et la diffusion est reproductible dans cet essai.

| Chemin vers l'hôte T5 | Ce qui a été mesuré |
|---|---|
| Debian → PC, port 28960 | Après les cinq intervalles, une nouvelle recherche a été transmise intacte. Aucune réponse du point de destination en deux secondes. |
| PC → sa propre IPv4 LAN, port 28960 | Le PC a reçu directement deux messages identiques de la PS5 puis a transmis le suivant à T5. Même délai sans réponse. En parallèle, le Debian a compté huit messages identiques à la référence historique en 55 secondes. |
| Debian depuis UDP 17476 → PC, ports 28960 puis 3074 | Six requêtes conformes reçues. Une requête fraîche envoyée vers chacun des deux ports, à 8,29 s d'intervalle. Aucun datagramme de l'IP du PC reçu en retour sur 17476, quel que soit le port émetteur, jusqu'à cinq secondes après le second envoi. |

Les allers-retours de contrôle avec 20 octets synthétiques ont réussi entre le Debian et le PC dans les deux sens et sur le PC seul, avec des programmes de test sur 17476. Ces contrôles vérifient le trajet UDP général. Ils ne démontrent pas que T5 a reçu ou interprété les requêtes. Le journal de T5 n'a révélé aucune ligne de diagnostic supplémentaire. La passerelle ne transmet pas les réponses d'essai à la console. L'entrée au salon et la synchronisation en partie restent à tester.

**Contrôle en sens inverse.** La photo de la PS5 confirme un salon « Partie LAN » sur Kino à 1/4. Pendant les 70 secondes couvrant sa création, le Debian n'a observé aucune annonce de la PS5 sur UDP 17476. Une requête directe standard de 15 octets envoyée depuis le PC est restée sans réponse en trois secondes. Lors d'un essai ponctuel séparé, avec accord explicite, le Debian a renvoyé une seule fois à cette PS5 sa propre demande de découverte de 20 octets. Aucune réponse en quatre secondes. Cet envoi unicast vers la console diffère d'une diffusion entre deux consoles.

La diffusion depuis le PC a ensuite obtenu la réponse native décrite en début de guide. Les envois directs et les diffusions ont donc donné des résultats différents dans ces essais.

## Mesures précédentes sur T5 Co-Op r5369

Pour garder les invitations PC, lancer **Play** normalement, puis **Zombies → En ligne → Partie privée → Amis**. Le [mode `-lan`](https://plutonium.pw/docs/game-features/command-line/lan/) désactive les services du compte. L'écran Zombies a affiché « En ligne » et « Solo » dans les deux modes pendant l'essai. Le [guide Plutonium](https://plutonium.pw/docs/custom-games/#t5) confirme que l'invitation Zombies se fait depuis le salon.

| Mesure séparée | Résultat observé |
|---|---|
| PS5, minute étiquetée « repos » | 34 diffusions de 20 octets, UDP 17476 vers 17476 |
| PS5, minute étiquetée « recherche » | 68 diffusions identiques à celles de la première minute |
| PC en mode LAN, 60 s au salon privé Kino | Aucune diffusion depuis les deux ports UDP du processus, 3074 et 28960. Les deux diffusions reçues provenaient de 57621. |
| PC connecté, salon privé Kino | Aucun retour reçu sur la boucle locale ni depuis Debian pour `getinfo xxx`. Le test du libellé `2getinfo xxx` a aussi expiré sur la boucle locale. |
| PC connecté, Kino en manche 1, profil temporaire `mods/t5zr_kino_test` | Aucune réponse sur la boucle locale Windows, en UDP sur 28960 et 3074, à `getinfo xxx` (avec ou sans saut de ligne), `getstatus xxx` (avec saut de ligne) ou `2getinfo xxx` (seul libellé après quatre octets `ff`, sans l'enveloppe PS5). |

Les 102 messages PS5 ont un motif commun. Deux octets `00 04` précèdent les quatre `ff`, suivis du texte `2getinfo xxx` et de deux octets de contrôle identifiés le 22 décembre. L'ancien lecteur attendait quatre `ff` dès le début et un nom commençant par une lettre. La correction distingue ce motif dans `framed_queries` et `idle_framed_queries`. Il reste exclu des requêtes qui peuvent ouvrir le relais général. Les journaux n'ont pas été rejoués.

La mesure PC de cinq minutes a reçu deux des trois témoins, un vers l'adresse de diffusion du sous-réseau et un vers `255.255.255.255`. La visibilité est donc partielle. L'hôte PC attendait au salon et la PS5 cherchait des parties à un autre moment. L'essai en manche 1 s'est limité au PC. L'absence de réponse sur la boucle locale ne suffit pas pour conclure à une incompatibilité.

Pendant cette manche, le journal local indique `PT5SP`, protocole `3141`, `listen server`, `sv_maxclients 4`, `mapname zombie_theater` et `net_port 28960`. Aucune réponse réseau n'a confirmé ces valeurs. Le journal confirme le chargement et l'exécution de `main` pour `zombie_resume.gsc` et `zombie_powerup_pacing.gsc`. Le HUD T5ZR était visible. Le test s'est terminé avant la manche 2, sans autre joueur. La reprise, la distribution des bonus et leur quota restent à tester dans ces conditions.

Un changement de profil en cours d'exécution peut conserver des valeurs du profil précédent. Le profil temporaire indiquait `zr_sv_valid 0` et `zr_sv_player_count 0` avec d'anciens champs encore présents. Sauvegarder les configurations avant l'essai et comparer les champs `zr_sv_*` après fermeture du jeu. Les deux profils habituels ont conservé leurs 450 champs lors de cet essai.

## Ce que les précédents permettent de reprendre

| Source | Résultat et portée pour cet essai |
|---|---|
| [Fiche PlayStation de Black Ops](https://www.playstation.com/fr-fr/games/call-of-duty-black-ops/) | Le Multijoueur officiel permet aux joueurs PS4 et PS5 de jouer ensemble et exclut le PC. La fiche ne documente aucun échange LAN Zombies avec T5. |
| [ials96 BO2 1.3.8](https://github.com/ials96/ials96-updates/releases/tag/v1.3.8) et [1.3.10](https://github.com/ials96/ials96-updates/releases/tag/v1.3.10) | L'auteur indique une entrée au salon en multijoueur BO2. Le chargement Steam vers PlayStation restait en échec. La [note Zombies 1.3.14](https://github.com/ials96/ials96-updates/releases/tag/v1.3.14) distingue aussi salon et partie entre versions console. |
| [Aperçu BO1 1.09 R3](https://github.com/ials96/ials96-updates/releases/tag/bo1-1.09-r3-preview-20261114) | Le test décrit du multijoueur LAN entre deux PlayStation, avec une console hôte modifiée. Windows exécutait l'outil d'accompagnement. Ce résultat ne démontre ni Zombies sur PS5 native ni un joueur T5 sur PC. |
| [Jeu LAN Plutonium](https://plutonium.pw/docs/custom-games/#lan-play) et [changements de r5346](https://plutonium.pw/docs/changelog/#r5346) | Utiliser T5 vers T5 comme témoin. Plutonium a modifié le protocole T5 SP, notamment les limites d'armes. Un même numéro de protocole visible ne suffit donc pas pour conclure. |

On reprend la séparation des étapes de test. L'outil Python est indépendant de ces projets. Le script GSC de sauvegarde intervient une fois que le moteur reconnaît les joueurs. Il ne négocie pas l'entrée réseau.

## 1. Vérifier le point de départ

Sur la PS5, relever la version du jeu et ouvrir **BO1 → Zombies**. Chercher une option LAN ou réseau local avec recherche de parties. Si elle manque, s'arrêter là et noter les choix affichés. Un salon en ligne, l'écran partagé et le menu Multijoueur ne permettent pas de valider cette piste.

Sur un réseau privé de test, placer PS5, Debian et PC sur le même sous-réseau IPv4 sans isolation Wi-Fi. Utiliser uniquement des appareils autorisés. Ne rien ouvrir sur Internet. Prévoir une session T5 de test sans scripts additionnels et sans accès à la sauvegarde habituelle. Ne pas commencer une nouvelle partie avec T5ZR actif pour cet essai.

Copier le ZIP dans le dossier personnel de Debian puis utiliser Bash et Python 3.10 ou plus récent. Aucun paquet pip, service système ni fichier du jeu n'est nécessaire. Pour construire le ZIP depuis le dépôt, voir le [mode manuel](lan-bridge-prototype.md). Pour transférer le paquet déjà construit depuis PowerShell à la racine du dépôt, remplacer `utilisateur@debian` par l'accès SSH habituel.

```powershell
scp .\.lan-bridge-local\t5zr-lan-campaign-03.zip utilisateur@debian:~/
ssh utilisateur@debian
```

Sur Debian, utiliser un dossier d'extraction neuf pour chaque version.

```bash
cd "$HOME"
python3 -m zipfile -e t5zr-lan-campaign-03.zip t5zr-lan-campaign-03
cd t5zr-lan-campaign-03
python3 tools/lan_bridge/check.py --json
ip -4 -brief address
umask 077
mkdir -p runs
```

Remplacer les exemples suivants. Prendre le vrai préfixe du réseau, par exemple `24` uniquement si le masque est `255.255.255.0`.

```bash
LAN_INTERFACE=enp1s0
PREFIX=24
PS5_IP=192.168.1.10
PC_IP=192.168.1.20

capture_broadcasts() {
    local device="$1" file="runs/$2.jsonl"
    sudo python3 tools/lan_bridge/capture.py --interface "$LAN_INTERFACE" \
        --host "$device" --broadcast-prefix "$PREFIX" --duration 60 --output "$file" &&
        sudo chown "$(id -u):$(id -g)" "$file"
}
```

## 2. Observer la PS5 avant de relayer

### Cas observé en Zombies sur UDP 17476

Pour les messages de 20 octets, privilégier `framed.py`. Le parcours guidé n'exige ni capture brute ni droits administrateur. Il utilise une écoute UDP temporaire de 30 secondes par étape. Il ne conserve ni fichier de paquets ni identifiant. Sur Debian il écoute la diffusion dirigée du sous-réseau. Sur Windows le port reçoit aussi des envois directs. Dans les deux cas, seule l'adresse source indiquée est prise en compte. Si le port est déjà occupé, laisser son utilisateur en place.

Pour observer sans envoyer de message, lancer cette commande sur Debian avec la PS5 disponible et le jeu fermé.

```bash
python3 tools/lan_bridge/framed.py check --ps5 "$PS5_IP/$PREFIX" --guided
```

Valider chaque étape avec Entrée. Pour chaque recherche, attendre « Début de l'écoute » avant de la lancer, puis l'actualiser deux fois.

| Étape | Écran PS5 | Condition pour poursuivre |
|---|---|---|
| `closed` | Jeu fermé | Aucun message de la PS5 vers UDP 17476 |
| `menu` | Zombies hors LAN | Même silence |
| `search` | Recherche LAN | Au moins deux messages identiques au format observé |
| `back` | Retour dans Zombies hors LAN | Même silence que dans le menu |
| `repeat` | Nouvelle recherche LAN | Au moins deux messages identiques à la première recherche |

Une variation des deux derniers octets, un autre port source ou un autre contenu sur ce port de destination bloque l'essai. Les 34 messages vus pendant l'ancienne période de repos empêchent de la considérer comme un témoin silencieux. En cas d'échec, regarder les compteurs de chaque phase et la visibilité des diffusions avant de conclure.

Pour mesurer la réaction d'un hôte T5 disponible, utiliser `trial` à la place de `check`. Préparer le salon au préalable et renseigner le `net_port` actuel. Cette commande refait les cinq étapes. Si les conditions sont réunies, quitter la liste des parties, appuyer sur Entrée puis lancer une **nouvelle** recherche au signal dans les 30 secondes.

```bash
read -r -p 'Port UDP du jeu hôte ? ' T5_PORT
python3 tools/lan_bridge/framed.py trial --ps5 "$PS5_IP/$PREFIX" --guided \
    --target "$PC_IP" --target-port "$T5_PORT"
```

L'outil envoie au PC le premier datagramme de la PS5 reçu pendant cette dernière écoute uniquement s'il correspond exactement aux 20 octets attendus et au port source. Il s'arrête au premier écart. Il attend au maximum deux secondes la première réponse du PC, sans la renvoyer à la console. **Aucun salon ne peut apparaître grâce à cette mesure seule.** Le relais général `compat.py bridge` reste fermé à ces requêtes encadrées.

| `trial.stage` | Observation |
|---|---|
| `ineligible`, `no_live_packet`, `unexpected_live_packet` | Aucun message transmis au PC |
| `receive_error` | Le système a signalé une erreur en réception |
| `no_reply` | Aucune réponse reçue pendant les deux secondes |
| `udp_reply` | Le PC a répondu. `info_response` indique si le nom direct `infoResponse` est lisible. Le contenu reste privé. |

Pour analyser hors ligne cinq journaux de `capture.py --broadcast-prefix`, remplacer `--guided` par `--captures` suivi des cinq fichiers dans l'ordre du tableau. Utiliser `check` pour rester hors ligne. Les journaux doivent provenir de la même interface avec le même filtre, se suivre sans chevauchement et durer chacun entre 10 et 120 secondes avec un écart maximal d'une seconde. Avec `trial`, seule la dernière écoute a lieu en direct. Aucun enregistrement n'est rejoué.

### Autres ports ou requêtes directes

Dans le menu Zombies, rester **hors recherche** pendant la première minute. Pour la seconde commande, ouvrir la recherche LAN après le démarrage de la capture et la relancer deux ou trois fois. Attendre la fin de chaque minute. Les noms de fichiers doivent être nouveaux à chaque essai.

```bash
capture_broadcasts "$PS5_IP" ps5-idle-01
```

```bash
capture_broadcasts "$PS5_IP" ps5-search-01
PS5_ARGS=(--ps5 "$PS5_IP/$PREFIX" runs/ps5-search-01.jsonl --idle runs/ps5-idle-01.jsonl)
python3 tools/lan_bridge/compat.py discover "${PS5_ARGS[@]}" > runs/discovery-01.json
cat runs/discovery-01.json
```

Le filtre enregistre uniquement les diffusions UDP IPv4 non fragmentées de l'appareil vers son sous-réseau ou `255.255.255.255`. Un switch ne copie généralement pas les échanges directs entre deux autres appareils vers Debian. IPv6, multicast et recherches uniquement en ligne échappent à ce test.

- `capture_completed` doit être vrai. Un arrêt anticipé, des compteurs incohérents ou des fichiers mélangés imposent une nouvelle mesure.
- `candidate_port` demande un port de destination unique supérieur à 1023 et au moins deux occurrences du même nom parmi `getinfo` et `getstatus`, après l'en-tête `ff ff ff ff`. Ces noms sont des hypothèses à vérifier sur la PS5. Le témoin `--idle` exclut un port déjà actif au repos.
- `framed_destination_ports` donne les ports des messages encadrés reconnus. La liste `shared_query_names_including_framed` rapproche les noms dans les recherches des deux clients, même si les messages sont structurés différemment. Seules les commandes directes alimentent `queries` et `candidate_port`.
- Si `candidate_port` vaut `null`, **ne pas lancer le relais**. Vérifier le menu, l'interface et le préfixe. `repeated_ports_absent_while_idle` signale aussi des diffusions inconnues. Refaire la mesure pour vérifier qu'elles suivent bien la recherche. Elles ne déclenchent jamais un relais automatique.

### Comparaison facultative avec les clients PC

Si Steam BO1 ou T5 propose réellement une recherche LAN en Zombies, reproduire séparément la deuxième minute avec le PC en **client qui cherche**. Fermer l'autre jeu. Omettre toute option et toute capture sans équivalent. Une connexion directe à une IP n'est pas une recherche en diffusion.

```bash
capture_broadcasts "$PC_IP" steam-search-01
# Passer de Steam à Plutonium avant la deuxième capture.
capture_broadcasts "$PC_IP" t5-search-01
python3 tools/lan_bridge/compat.py discover "${PS5_ARGS[@]}" \
    --steam "$PC_IP/$PREFIX" runs/steam-search-01.jsonl \
    --t5 "$PC_IP/$PREFIX" runs/t5-search-01.jsonl
```

Comparer les noms communs par client et les valeurs `protocol` visibles pour **la même requête**. `unknown` indique une valeur absente ou ambiguë. `same` et `different` décrivent uniquement les champs lisibles. Vérifier que les captures de référence sont complètes. Steam n'est jamais un intermédiaire obligatoire.

### Comparer deux intervalles hors ligne

Dans l'exemple ci-dessous, le journal PC couvre cinq minutes. Le salon privé était ouvert de la seconde 210 à la seconde 270. Adapter les bornes et les ports source à la session réelle.

```bash
python3 tools/lan_bridge/compare_broadcasts.py \
    --ps5 "$PS5_IP/$PREFIX" runs/ps5-search-01.jsonl --ps5-start 0 --ps5-end 60 \
    --pc "$PC_IP/$PREFIX" runs/t5-pc-01.jsonl --pc-ports 3074 28960 \
    --start 210 --end 270
```

Les temps partent du début de chaque capture. La borne finale est exclue. Vérifier `capture_completed` pour les deux fenêtres. `pc_all` contient toutes les diffusions retenues du PC. `pc_selected` filtre leurs ports source. Une taille commune ne suffit pas pour conclure à un message identique. `common_exact_payloads` compte les contenus distincts partagés. Le rapport omet les adresses, les messages bruts et leurs empreintes.

## 3. Relayer une requête directe avec un port candidat

Préparer l'hôte T5 en LAN privé sur Kino. Relever `shortversion` et la valeur réelle de `net_port` dans la console du jeu. Vérifier avec `ss -lun` sur Debian que le port candidat est libre. Laisser intacts les services déjà présents.

```bash
read -r -p 'Valeur de net_port sur le PC T5 ? ' T5_PORT
python3 tools/lan_bridge/compat.py bridge "${PS5_ARGS[@]}" \
    --target "$PC_IP" --target-port "$T5_PORT" --duration 120 \
    --output runs/relay-01.jsonl
```

Attendre `Start a new PS5 search now`, puis relancer la recherche sur PS5. La capture précédente ne sert qu'à choisir le port et les noms attendus. Aucun paquet enregistré n'est rejoué. Le relais écoute sur toutes les interfaces IPv4 du Debian pour recevoir les diffusions et accepte uniquement l'IP de la PS5. Il attend une nouvelle requête reconnue avant de transmettre les messages de ce flux à la seule cible T5. Un port source est admis par défaut. Chaque port admis dispose d'une socket de retour dédiée.

Un rapport s'affiche à l'arrêt. Pour le relire hors ligne, utiliser la commande suivante.

```bash
python3 tools/lan_bridge/compat.py report runs/relay-01.jsonl
```

| `stage` | Ce qu'on a mesuré | Étape suivante |
|---|---|---|
| `no_client_traffic` | Aucune requête transmise | Relancer après le signal de départ et regarder `dropped_before_discovery`. |
| `sent_to_host` | Envoi vers le PC sans retour observé | Vérifier le port, l'état du salon et le témoin T5 vers T5. |
| `two_way_udp` | Aller-retour sur le même flux | Relever ce que la PS5 affiche. |
| `discovery_response_observed` | Un nom de réponse attendu suit la demande sur le même flux | Vérifier visuellement le salon. L'ordre des noms ne prouve pas la correspondance des identifiants de requête. |

Lire `issues` avant de conclure. Si `client_port_limit` apparaît et que la console utilise réellement plusieurs ports, refaire un essai avec `--max-client-ports 2` et un nouveau journal. La limite absolue est quatre pour la même IP et un seul port de destination. `network_error`, `transport_limit` ou un bilan incohérent rendent l'essai incomplet. Les limites partagées sont de 2 000 datagrammes, 8 Mio utiles et 200 datagrammes par seconde. Une coupure à cette limite ne prouve aucune incompatibilité du jeu.

## 4. Distinguer découverte et partie jouable

Relever séparément le salon visible, l'entrée des deux joueurs, le chargement de Kino et la synchronisation des manches, ennemis et scores. Le relais court sert à la découverte. Il n'est pas dimensionné pour une partie entière. Une adresse intégrée au message ou un nouveau port de destination peut faire sortir le trafic du relais. Conserver l'erreur exacte et l'étape atteinte. Ne tester ensuite T5ZR que si le jeu de base fonctionne et que le moteur fournit deux GUID distincts et stables.

Pour arrêter, utiliser Ctrl+C ou attendre la limite. Aucun service ne subsiste. Les `.jsonl` privés contiennent des adresses et des messages bruts. Ne partager que la sortie JSON réussie de `compat.py discover` ou `report`, les versions et l'étape affichée à l'écran. Supprimer les journaux locaux après diagnostic. Aucun changement de pare-feu, DNS, routage ou fichier de jeu n'est requis par ces scripts.
