> Earlier experiments / Essais antérieurs · [Current results / Résultats actuels](../README.md)

# Black Ops Zombies LAN Bridge · PS5 & Plutonium T5

[Français](#français) · [English](#english)

## Français

**La PS5 affiche le salon Kino du PC grâce à la passerelle. Elle ne parvient pas encore à le rejoindre.** Les deux joueurs qui ont atteint le même salon jouaient tous les deux sur PC, via les invitations Plutonium. Aucun essai n’a validé une manche commune sur PS5 et PC.

### Résultats sur Kino der Toten

| Essai | Observation |
| --- | --- |
| Deux PC avec Plutonium T5 r5369 en ligne | L’invitation a abouti. Les deux écrans affichaient **2/4** dans le même salon privé, sans lancer de manche. |
| Recherche LAN sur PS5, version affichée 73.7.2 | La console a affiché les annonces de test au format 3145 avec la bonne carte et le nombre de joueurs attendu. Lors du contrôle en 3141, la liste est restée vide. Le jeu sur PC utilisait toujours 3141. |
| PS5 vers le salon privé à 2/4 | L’entrée dans le salon a échoué après la sélection, en accès direct et via le relais. Le groupe n’est pas passé à 3/4. |
| Deux PC en System Link | Le PC hôte a créé un groupe avec `systemlink 1`, `onlinegame 0` et `zombiemode 1`. Sur le second PC, « Rejoindre partie » a laissé l’écran vide. En 150 secondes, le serveur Debian n’a observé aucune diffusion provenant de ces deux PC sur les ports surveillés. |
| Connexion directe entre ces deux PC | Le client a reçu `connectRes`, puis les informations du mod, sans fichier à télécharger. Il est revenu à `frontend` avec l’erreur `EXE_ERR_CANNOTJOININPROGRESS`. Aucune manche n’avait démarré. Aucun des deux journaux n’a signalé `joinParty`. |

La commande `connect` a confirmé que les deux PC pouvaient échanger. La cause du refus reste ouverte. Le contrôle passif du Debian ne voyait que les diffusions IPv4 sur les ports UDP 3074, 17476 et 28960 à 28969. Les échanges directs entre les PC échappaient à cette écoute.

### Ce que fait le navigateur de serveurs

Sur le PC, l’analyse statique de T5 relie `RefreshServers` à la commande `localservers` pour la source 0. Quand une entrée valide est sélectionnée, `JoinServer` peut appeler `CL_ConnectParty`. Cette seconde étape reste à vérifier dans Zombies.

**Contrôle en jeu.** Un menu de test isolé a exécuté une seule fois `uiScript RefreshServers` en mode LAN. La source est restée à 0. Après l’action, `ui_lastServerRefresh_0` indiquait la minute du test. Pendant les 70 secondes qui ont couvert le repos et l’actualisation, le Debian n’a vu aucune diffusion du PC sur les mêmes ports. Ce résultat confirme le passage dans le menu. Il ne permet pas de savoir si un paquet a quitté le PC.

**Deuxième actualisation avec Windows et Debian.** L’heure de recherche a changé dans le jeu. PktMon, limité aux compteurs des interfaces réseau, n’a affiché aucune ligne de trafic pour les diffusions UDP filtrées. Le Debian n’a vu aucune diffusion correspondante pendant sa deuxième fenêtre de 70 secondes. Aucun paquet n’a été enregistré.

**Prochain contrôle.** Vérifier les deux compteurs avec une diffusion témoin connue. Sans ce témoin, on ne peut pas exclure une limite de mesure. Le test ne couvrait ni les échanges directs ni les autres ports. L’entrée dans un groupe LAN reste à démontrer avec deux joueurs visibles sur les deux écrans avant de charger Kino.

### Séparer les trois étapes

| Étape | Critère de réussite |
| --- | --- |
| Découverte | La console affiche la bonne carte, le mode et l’occupation annoncée. |
| Admission | La console et le PC affichent les deux joueurs dans le même salon avant le lancement. |
| Partie | Les deux joueurs voient les mêmes actions et passent ensemble à la manche suivante. |

Une annonce peut faire apparaître un salon même si l’hôte refuse la connexion. Il faut donc valider chaque étape sur les deux écrans.

### Construire une annonce visible

1. **Choisir l’hôte.** Pour jouer avec des amis PC, partir du salon privé Zombies ouvert dans le client connecté. Le [guide Plutonium pour T5](https://plutonium.pw/docs/custom-games/#t5) décrit les invitations depuis ce salon. Pour isoler le comportement d’un serveur dédié, utiliser un essai séparé.
2. **Attendre la recherche de la console.** Vérifier qu’elle vient de l’appareil prévu sur le réseau local. Regrouper les recherches rapprochées et limiter les réponses. Recontrôler l’hôte juste avant de répondre.
3. **Préparer la fiche.** Employer le format de découverte de la console. Décrire le salon avec un nom de test, la carte, le mode et les places confirmées. La passerelle ne change pas la version du jeu sur le PC.
4. **Indiquer une destination réelle.** Si un relais est utilisé, ouvrir son point de réception sur le réseau local avant de l’annoncer. En accès direct, vérifier que le port annoncé appartient toujours au client du jeu.
5. **Calculer la somme de contrôle.** Additionner les mots en ordre réseau selon le principe du complément à un de la [RFC 1071](https://www.rfc-editor.org/rfc/rfc1071). Exclure le préfixe de direction et le contrôle final. Pour une longueur impaire, placer le dernier octet isolé dans la partie basse du dernier mot. Le zéro d’alignement sert uniquement au calcul. Ajouter le contrôle après avoir finalisé la fiche.
6. **Répondre en diffusion locale dirigée.** Utiliser le sous-réseau de l’interface qui dessert la console. Vérifier le résultat dans la liste LAN. Un appareil tiers qui reçoit la diffusion confirme uniquement le trajet jusqu’à lui.

Les [travaux sur la découverte dans Black Ops II](https://github.com/Arturox4/bo2-ps5-crossplay-research/blob/main/docs/FINDINGS.md#41-game-discovery) ont orienté les essais de diffusion et d’annonce de l’adresse. La gestion du dernier octet ci-dessus concerne Black Ops Zombies.

### Choisir où héberger le salon

**PC hôte avec Amis.** Démarrer Plutonium en ligne et rester dans le salon privé Zombies avant la première manche. Le [mode LAN de Plutonium](https://plutonium.pw/docs/game-features/command-line/lan/) désactive les services du compte. Laisser le jeu gérer les invitations et faire tourner la passerelle dans un processus séparé. Pour le premier essai, garder le profil standard sans charger de mod de menu. Plutonium [vérifie le mod actif à la connexion](https://plutonium.pw/docs/changelog/#r4837).

**Serveur dédié et Debian.** Un serveur de jeu dédié est une autre cible d’essai. Debian peut observer les diffusions sur le même réseau ou héberger le relais. La recherche vise directement une [adresse de diffusion IPv4](https://www.rfc-editor.org/rfc/rfc919.html) sans résoudre de nom. Changer les DNS de la console ne redirige donc pas cette recherche vers un serveur distant. Vérifier séparément si le dédié répond aux demandes de session et si un client peut effectivement le rejoindre.

### Vérifier l’entrée dans le salon

Garder le PC dans le salon privé sans lancer la carte. Comparer un accès direct et un relais limité aux deux appareils. Dans le second cas, vérifier les deux extrémités avant de confirmer l’adresse du relais, puis transporter les messages intacts dans les deux sens. Garder la même adresse de retour pendant l’essai. Arrêter si l’hôte change ou quitte le salon.

Vérifier séparément que la console sélectionne le salon, que le client PC répond et que les deux jeux acceptent la session. Si l’un des jeux répète la même demande, vérifier les diagnostics officiels avant d’attribuer l’échec à une version ou à un réglage. Ne pas inventer d’identité ni de données d’authentification.

#### Comparer les trajets

1. Essayer une annonce qui désigne directement le port du jeu hôte. Dès la sélection, la passerelle ne voit plus les échanges entre les jeux.
2. Pour isoler le rôle de l’adressage, comparer un relais qui contacte le jeu sur la boucle locale avec un relais qui réutilise le même port et la même adresse privée du PC dans les deux sens. Garder la carte et l’occupation inchangées. Ne transmettre que les messages des deux extrémités prévues et les laisser intacts.
3. Comparer les étapes visibles et les seules catégories de diagnostic que le jeu fournit. Un journal silencieux ne permet pas de dire si la demande a été examinée. Une différence de séquence mérite une vérification sur les deux écrans.
4. Refaire le contrôle avec un ami PC déjà présent dans le salon. Confirmer l’occupation affichée avant de générer la nouvelle fiche. Les places d’une ancienne sauvegarde et le statut en ligne d’un ami ne permettent pas de compter les joueurs présents.

Ces contrôles sont expérimentaux. La [fiche PlayStation](https://store.playstation.com/fr-fr/concept/10017657) annonce le jeu entre générations PlayStation et exclut la prise en charge du multijoueur avec les autres plateformes.

### Valider le mod côté hôte

Après une partie commune réussie sans mod, installer [T5 Zombies Resume](https://github.com/GabGaabS/T5-Zombies-Resume) sur l’hôte uniquement. Vérifier les effets partagés des bonus, puis la sauvegarde en fin de manche et la reprise avec les deux joueurs. Chacun doit retrouver son propre équipement et son score, même si l’ordre de connexion change. Un invité dont le jeu ne fournit pas d’identité stable doit laisser les emplacements sauvegardés intacts.

### Confidentialité

Les essais se font sur un réseau privé avec des appareils autorisés. Ce dépôt publie la méthode et une synthèse des résultats. Les captures, journaux, paramètres locaux, identifiants et fichiers de session restent privés. Aucune version de cross-play prête à installer n’est disponible.

---

## English

**The PS5 can see the PC’s Kino lobby through the bridge. It still cannot join.** The two players who reached the same lobby were both on PC, using Plutonium invitations. We have yet to play a round across PS5 and PC.

### Results on Kino der Toten

| Test | Observation |
| --- | --- |
| Two PCs running Plutonium T5 r5369 online | The invitation worked. Both screens showed **2/4** in the same private lobby without starting a round. |
| PS5 LAN search, displayed version 73.7.2 | The console listed the 3145 test announcements with the expected map and player count. The list stayed empty in the 3141 control. The PC game used 3141 throughout. |
| PS5 joining the 2/4 private lobby | Both the direct and relayed attempts failed after selection. The party never reached 3/4. |
| Two PCs using System Link | The host created a party with `systemlink 1`, `onlinegame 0` and `zombiemode 1`. On the second PC, choosing Join Game left a blank screen. The Debian observer saw no broadcasts from either PC on the monitored ports over 150 seconds. |
| Direct connection between those two PCs | The client received `connectRes` and the mod information. No files needed downloading. It returned to `frontend` with `EXE_ERR_CANNOTJOININPROGRESS`. No round had started. Neither log showed `joinParty`. |

The direct `connect` test confirmed that the PCs could exchange messages. The cause of the rejection remains open. The passive Debian observer covered IPv4 broadcasts on UDP ports 3074, 17476 and 28960 through 28969. Direct traffic between the PCs was outside its scope.

### What the server browser does

Static analysis of the PC game links `RefreshServers` to `localservers` for source 0. With a valid entry selected, `JoinServer` can call `CL_ConnectParty`. That second step still needs verification in Zombies.

**In-game check.** An isolated test menu ran `uiScript RefreshServers` once in LAN mode. The source stayed at 0. After the action, `ui_lastServerRefresh_0` showed the minute of the test. During the 70 seconds covering idle time and the refresh, Debian saw no broadcasts from the PC on the same ports. This confirms that the menu action ran. Whether a packet left the PC remains unknown.

**Second refresh with Windows and Debian.** The in-game refresh time changed. PktMon ran in network adapter counters-only mode and showed no traffic rows for the filtered UDP broadcasts. Debian saw no matching broadcasts during its second 70-second window. No packets were saved.

**Next check.** Verify both counters with a known control broadcast. Until then, a measurement limitation remains possible. The test did not cover direct traffic or other ports. LAN party admission still requires both players to appear on both screens before Kino loads.

### What counts as success?

| Stage | Pass condition |
| --- | --- |
| Discovery | The console lists the correct map, mode and advertised player count. |
| Admission | Both screens show both players in the same lobby before the game starts. |
| Gameplay | Both players see the same actions and advance to the next round together. |

Check each stage on both screens. A lobby can be visible even when the host rejects the connection.

### Making a lobby visible

1. **Choose the host.** To keep PC invitations, start in an online Zombies private lobby. See [Plutonium’s T5 guide](https://plutonium.pw/docs/custom-games/#t5). Test dedicated servers separately.
2. **Wait for the console search.** Confirm the request came from the intended LAN device. Group closely spaced requests, limit replies and recheck the host before replying.
3. **Build the listing.** Use the console’s discovery format, a test name and the confirmed map, mode and occupancy. The bridge leaves the PC game version unchanged.
4. **Advertise a live endpoint.** Start the LAN relay before advertising its address. For a direct route, verify that the host game still owns the advertised port.
5. **Compute the checksum.** Sum network-order words using the one’s-complement method in [RFC 1071](https://www.rfc-editor.org/rfc/rfc1071). Exclude the direction prefix and the final checksum field. For an odd number of bytes, this game places the last byte in the **low** half of the final word. The padding zero is used only for the calculation. Append the checksum once all fields are final.
6. **Send a subnet-directed broadcast.** Use the interface serving the console. Check the console’s LAN list. A third device receiving the broadcast confirms delivery only to that device.

[Black Ops II discovery research](https://github.com/Arturox4/bo2-ps5-crossplay-research/blob/main/docs/FINDINGS.md#41-game-discovery) informed the broadcast and address tests. The odd-byte rule above comes from the original Black Ops Zombies tests.

### Hosting options

**PC host with Friends.** Keep Plutonium online and stay in the private lobby before round one. [Plutonium LAN mode](https://plutonium.pw/docs/game-features/command-line/lan/) disables account services. Let the game handle invitations and run the bridge as a separate process. Start with the standard profile and no menu mod. Plutonium [checks the active mod on connection](https://plutonium.pw/docs/changelog/#r4837).

**Dedicated server and Debian.** Debian can observe LAN broadcasts or run a relay. Discovery targets an [IPv4 broadcast address](https://www.rfc-editor.org/rfc/rfc919.html) directly, so changing the console’s DNS will not redirect that search to a remote server. Check separately whether the dedicated server answers session requests and whether a client can join.

### Checking admission

Keep the PC in the private lobby without loading the map. Check selection on the console, a response from the PC and acceptance by both games separately. Use the games’ diagnostics to investigate repeated requests. Never fabricate identities or authentication data.

1. Advertise the host game port directly. After selection, the bridge no longer sees traffic between the games.
2. Compare a relay that contacts the host over loopback with one using the same private PC address and port in both directions. Keep the map and occupancy fixed. Verify both endpoints, forward their messages unchanged and keep the return address stable. Stop if the host changes or leaves.
3. Compare visible steps and diagnostic categories on both sides. A silent log cannot establish whether the game processed a request.
4. Repeat with a PC friend already in the lobby. Verify occupancy on screen before building the new listing. Saved roster slots and online status do not establish who is present.

These tests are experimental. The [PlayStation listing](https://store.playstation.com/fr-fr/concept/10017657) describes cross-generation PlayStation support and excludes multiplayer with other platforms.

### Testing the host mod

After a successful unmodified cross-platform game, install [T5 Zombies Resume](https://github.com/GabGaabS/T5-Zombies-Resume) on the host only. Check shared power-up effects, then save at a round boundary and resume with both players. Verify each player’s equipment and score even if they reconnect in reverse order. A guest without a stable game identity must leave saved slots intact.

### Privacy

Use a private network and authorized devices. This repository publishes the method and summarized findings. Packet captures, logs, local settings, identifiers and session files stay private. There is no installable cross-play release.
