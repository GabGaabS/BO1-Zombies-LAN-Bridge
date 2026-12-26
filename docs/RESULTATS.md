# Pourquoi la PS5 voit Kino sans pouvoir rejoindre

[Accueil](../README.md) · [Données agrégées](mesures-udp.csv) · [Carnet complet](lan-crossplay.md) · [English](#english)

**Bilan du 26 décembre 2026.** La découverte fonctionne dans les configurations testées. La PS5 affiche le salon puis « La session de jeu n’est plus disponible ». Seuls les deux PC ont occupé ensemble un salon, par invitation Amis. La cause exacte du refus PS5 reste inconnue.

## But et matériel de test

L’objectif est de réunir sur un réseau local privé des joueurs de BO1 Zombies, sur Kino der Toten, avant de charger une manche. Les essais associent un PC hôte, un second PC servant de témoin et une PS5 native. Les deux PC utilisent Plutonium T5 Co-Op sous Windows. Les premières mesures portent sur r5369 et la série comparative sur r5417. La version PS5 73.7.2 figure dans les relevés initiaux. Un poste Debian a aussi servi à observer la découverte. Le mod de sauvegarde T5ZR n’intervient pas dans la validation de l’entrée au salon.

Le PC hôte utilise soit un profil LAN isolé avec le menu de test, soit le menu standard connecté. L’invité PC utilise le navigateur LAN du profil isolé ou une invitation Amis en mode connecté. Même sur un seul réseau privé, ces deux parcours sollicitent des fonctions différentes du jeu. Tous les nombres de joueurs ci-dessous sont relevés avant la manche.

## Ce qui a été essayé

1. **Trouver le salon.** La passerelle reconnaît la recherche console et adapte la fiche de découverte PC 3141 au format 3145. La PS5 a affiché le serveur dédié à 0/4 puis 1/4, et le salon privé à 1/4 ou 2/4. Comparées hors longueurs variables du nom et de `hw`, une fiche native PS5 et une fiche traduite mesuraient toutes deux 251 octets. L’affichage et la taille valident une partie du format. La version que la console utiliserait pour demander une place reste inconnue.
2. **Tester l’accès au PC.** En LAN isolé, le relais a transmis une seule demande, puis les six demandes d’un autre essai. Aucun retour sur le socket prévu en 15 s dans les deux cas. Un contrôle ultérieur a aussi compté les autres ports de retour sans en trouver. Le contrôle de lecture Windows a ensuite permis de comparer la réception UDP avec les lectures attribuées au jeu.
3. **Retirer la traduction de l’expérience.** Le second PC a trouvé un seul salon à 1/4 avec la fiche PC 3141 intacte de l’hôte connecté. Après confirmation, le journal invité a signalé une adresse en attente, `CL_ConnectParty`, une expiration puis `WSAENETUNREACH` et `EXE_HOSTUNREACH`. Le fixe est resté à 1/4 avec `no_join_marker`. Le second essai a mesuré chaque étape sur les deux cartes réseau.
4. **Établir un témoin positif.** Les deux PC ont utilisé les menus standard connectés. L’hôte a rouvert un salon privé. L’option pour rejoindre directement était grisée chez l’invité. Après une invitation Amis acceptée, le journal de l’hôte confirme dans l’ordre l’invitation, la demande pour un joueur et son admission. Les deux écrans indiquaient 2/4.
5. **Comparer avec la console.** La PS5 a vu le groupe de deux PC. En direct, la passerelle n’observait plus le trafic après la découverte. Avec le relais, le jeu a lu les messages et répondu. Le groupe n’est jamais passé à 3/4. Après le refus, un PC a pu quitter le groupe et revenir par une nouvelle invitation. Deux fiches LAN avaient une référence identique. Ce constat ne démontre pas qu’elle est acceptée en mode connecté.

## Lire les mesures

Les lettres renvoient au [CSV](mesures-udp.csv). Chaque lettre désigne un essai indépendant. Les cellules vides représentent les données indisponibles ou sans objet. Un zéro représente un compteur observé à zéro. Les adresses, noms, valeurs de session et heures absolues ont été omis.

### A et B · Compteurs des cartes réseau

PktMon suivait tous les ports UDP entre les deux IPv4 privées. Dans A, chaque ligne donne la variation pendant une phase. Dans B, la dernière ligne est un cumul qui comprend le temps passé au salon. Un datagramme envoyé puis reçu compte aux deux extrémités.

| Essai et phase | Hôte émis | Invité reçus | Invité émis | Hôte reçus |
| --- | ---: | ---: | ---: | ---: |
| A · Envoi de la fiche au navigateur LAN | 1 | 1 | 0 | 0 |
| A · Recherche R et réponse | 1 | 1 | 1 | 1 |
| A · Confirmation C puis Y jusqu’à l’erreur | 0 | 0 | 0 | 0 |
| B · Invitation Amis, relevés finaux | 352 | 352 | 354 | 354 |

Dans A, le trafic de recherche passe dans les deux sens. Aucun envoi direct supplémentaire n’est visible après confirmation. Le filtre ne couvre ni les autres destinations, ni la diffusion, ni la boucle locale. Il n’isole pas les programmes. Dans B, les relevés finaux ont moins de deux secondes d’écart. Le premier relevé de l’invité après acceptation indiquait déjà 13 envois et 11 réceptions. Les cumuls ne donnent ni la taille de l’échange d’entrée ni une mesure de latence.

[Étapes et relevés intermédiaires](lan-crossplay.md#compteurs-simultanés-du-fixe-et-du-portable)

### C, D et E · Observation Windows sur UDP 3074 chez l’hôte

| Essai | Arrivées UDP | Lectures attribuées au jeu | Rejets Windows observés | Résultat |
| --- | ---: | ---: | ---: | --- |
| C · PC invité par Amis | 16 | 16 | 0 | Admission, 1/4 → 2/4 |
| D · PS5 relayée vers le groupe connecté | 7 | 7 | 0 | Sept retours, 2/4 → 2/4 |
| E · PS5 relayée vers le salon LAN isolé | 6 | 0 | 0 | Aucun retour observé, 1/4 → 1/4 |

Dans D, le relais a vu une première réponse puis six autres. Il a classé au moins une réponse `bad_security_id`. Le journal du jeu n’a ajouté aucune ligne pendant les 15 secondes observées. La taille des réponses ne permet pas de leur attribuer à toutes le même statut. L’erreur affichée en direct ne suffit pas non plus à identifier ce statut.

Dans E, aucune lecture n’a pu être attribuée au jeu sur le trajet observé. L’instrumentation peut manquer une lecture. Une demande locale de réglages distincte a produit une lecture attribuée en mode connecté et zéro en LAN isolé, sans réponse dans les deux cas. Arrivée réseau, lecture, réponse, demande de place et admission sont cinq observations différentes.

[Comparaison Windows et protocole de mesure](lan-crossplay.md#comparer-une-invitation-amis-avec-lessai-ps5) · [Essai console sur le groupe connecté](lan-crossplay.md#t5zr-amis)

## Ce que les scripts ont corrigé

- [invitation_witness.py](../tools/lan_bridge/invitation_witness.py) sépare les deux historiques PS5 dans `ps5_history`. L’ancien champ `ps5` correspond au LAN isolé, précisé par `ps5_profile`. Comparer les relevés courants avec le bon profil.
- [party_link.py](../tools/lan_bridge/party_link.py) distingue les refus reconnus et retransmis (`exchange.bad_security_id.forwarded`) de ceux observés et écartés (`not_forwarded`). Un envoi ne démontre pas la réception sur PS5. Les anciens résultats ne permettent pas de ventiler rétroactivement les sept réponses.
- [Measure-KinoPair.ps1](../tools/Measure-KinoPair.ps1) généralise le compteur des deux PC sans intégrer leurs adresses. Cette version publique a été contrôlée hors jeu. Les mesures historiques précèdent cette généralisation.

Ces changements améliorent le diagnostic. Aucun n’a validé une entrée de la console.

## Blocages et limites de l’assistance

**Blocage PC.** L’échec de A se situe entre la recherche réussie et le premier envoi direct observable après confirmation. Le profil de l’invité, le menu, la session et la manière de rejoindre diffèrent de B. L’erreur réseau survient après l’expiration. Sa cause n’est pas isolée.

**Blocage PS5.** Dans D, la preuve de lecture et les réponses rendent insuffisante l’hypothèse d’une simple perte de tous les paquets. Le statut du relais ne désigne aucun champ à corriger. Aucune spécification de session commune validée ni trace applicative interne de la PS5 n’était disponible. Les numéros 3141 et 3145 concernent les fiches observées. Aucun refus explicite pour version incompatible n’a été constaté dans cette série.

**Ce que l’assistant a refusé.** La demande portait aussi sur l’enregistrement du contenu de l’invitation PC réussie pour le comparer à la session PS5 et faire accepter celle-ci. L’assistant a refusé cette analyse visant à reproduire une authentification, ainsi que l’extraction, la déduction, la fabrication, la substitution ou le rejeu de données de sécurité pour franchir le contrôle de session. Les mesures de l’invitation réussie fournissent des compteurs et des événements. Il n’existe donc aucune comparaison octet par octet de ces deux négociations dans ce dossier.

L’objectif déclaré du projet est l’interopérabilité LAN. Cette limite de l’assistance ne constitue aucun avis sur la légalité du projet ou sur les conditions d’utilisation. Le projet exclut aussi le contournement de Steam ou de l’anti-triche, l’injection et la modification de la mémoire du jeu.

## Prochain test utile

1. **Isoler le cas A.** Sur les deux PC de même version, relever les profils, les menus, les interfaces actives et les compteurs avant l’essai. Refaire le [test avec fiche native](lan-crossplay.md#test-pc-vers-pc-sur-le-salon-connecté) depuis un salon neuf à 1/4. Confirmer seulement si un unique salon attendu apparaît. Relever les variations après la fiche, après R et après C puis Y. Arrêter avant la manche.
2. **Garder une comparaison interprétable.** Refaire le témoin Amis sur les mêmes machines. Dans les variantes suivantes, modifier un seul facteur à la fois lorsque le jeu le permet. Si le profil et le menu doivent changer ensemble, le signaler. Comparer les indications du client, le premier trafic direct visible, la demande de place et l’admission. Rétablir les réglages initiaux, notamment `logfile`.
3. **Choisir la suite selon la mesure.** Si le compteur reste à zéro, vérifier l’interface et la destination annoncées par les diagnostics pris en charge côté invité. Si des datagrammes arrivent, rechercher les lectures puis les marqueurs d’admission chez l’hôte. Si le jeu exige une session de plateforme, demander aux mainteneurs quel mode LAN et quelle interface d’interopérabilité sont pris en charge. La modification d’un champ de découverte ne se justifie que par une erreur de découverte reproductible.
4. **Valider séparément la console.** Un joueur supplémentaire doit être visible sur tous les écrans du même groupe, avec la demande et l’admission correspondantes chez l’hôte. Il faut ensuite un essai distinct de chargement de carte et de synchronisation d’une manche. Ces deux validations restent ouvertes.

### Refaire le comptage sur les deux PC

Utiliser un LAN privé de confiance en /24 et une fenêtre PowerShell administrateur sur chaque PC. Ne pas utiliser PktMon en parallèle. Le script exige une liste de filtres vide au départ. Donner à chaque variable sa valeur locale, puis inverser les adresses sur l’autre PC. Choisir le profil de **la machine qui exécute la commande**.

```powershell
$IPv4Locale = Read-Host "IPv4 locale"
$IPv4Distante = Read-Host "IPv4 de l'autre PC"
.\tools\Measure-KinoPair.ps1 -LocalAddress $IPv4Locale -PeerAddress $IPv4Distante -Profile Connected -Seconds 180
```

Utiliser `-Profile LAN` pour l’invité isolé. Le script vérifie les ports du jeu avant le comptage, 28960 et 3074 pour le profil connecté, 28964 et 3074 en LAN. Il affiche des cumuls par carte. Comparer les variations d’une même carte. Ne pas additionner toutes les cartes. Attendre la confirmation du nettoyage. En cas d’ambiguïté sur les filtres, vérifier l’état de PktMon avant un nouvel essai. [Test hors ligne du compteur](../tests/installer/test-measure-kinopair.ps1).

## Vérification de la publication

Sur une copie des sources exportée par Git sous Windows, les deux démos de découverte ont fonctionné. La démo de session s’arrête à `ready_for_game_transport`, avec `compatibility_established` à `false`.

| Vérification hors jeu | Résultat |
| --- | --- |
| Tests Python | 566 recensés, 559 réussis, 7 ignorés car spécifiques à Linux ou Unix |
| Scripts de test PowerShell 7 | 6 réussis, dont le compteur à deux PC et le panneau d’hôte avec des données fictives |
| [Observateur C++](../tests/lan_bridge/test_receive_observer.cpp) | Test des événements synthétiques 32 et 64 bits réussi, sans ouvrir de session de traçage |

Le parseur Windows PowerShell 5.1 a accepté le compteur et son test. La stratégie d’exécution locale a bloqué le test sous cette version. Le compteur généralisé reste à valider en jeu. Les résultats réseau proviennent des essais décrits dans le carnet.

Pour refaire les contrôles Python, utiliser les [commandes du README](../README.md#contrôles-hors-jeu--offline-checks). Pour le contrôle C++, utiliser une invite développeur Visual Studio avec le SDK Windows et les commandes suivantes depuis la racine du dépôt.

```bat
cl /nologo /std:c++17 /EHsc /O2 /W4 /MT /Fe:test-observer.exe tests\lan_bridge\test_receive_observer.cpp advapi32.lib ws2_32.lib iphlpapi.lib
test-observer.exe
```

### Ce qui est publié

Le [carnet](lan-crossplay.md) conserve les essais antérieurs et leurs limites, y compris les résultats négatifs. Le [prototype initial](lan-bridge-prototype.md) documente la première méthode de découverte. Le [paquet de diagnostic](../tools/lan_bridge/package.py) repose sur une liste explicite de fichiers. Le dépôt contient aussi les utilitaires facultatifs de transfert de journaux et leurs tests. Les commandes de transfert et les paquets personnalisés peuvent exposer des données privées. Elles sont inutiles pour reproduire le comptage ci-dessus.

Ne joindre aux contributions aucun journal brut, capture, profil, adresse réelle, identifiant, clé, invitation, fichier de jeu ou archive personnalisée. Utiliser uniquement des exemples fictifs, les versions et des agrégats.

## English

The experiment targets a pregame Kino der Toten lobby on a private LAN. PS5 discovery worked for both dedicated and private PC lobbies. Selecting the advertised lobby failed. The only verified 2/4 admission was between two online PCs. A third player was never admitted from PS5.

- **A and B in the [CSV](mesures-udp.csv)** count all direct UDP between two private IPv4 addresses. A LAN guest received an unchanged PC listing from an online host. Discovery worked in both directions. No additional direct UDP was counted after confirmation. The Friends control admitted the second PC. Its cumulative totals include time spent in the lobby. The profile, menu, session and join method all changed.
- **C, D and E** are separate Windows observations on host UDP 3074. The PC invitation yielded 16 arrivals and 16 attributed reads. With two PCs already present, the relayed PS5 trial yielded seven arrivals, seven attributed reads and seven replies. The relay identified at least one `bad_security_id`. The isolated LAN host showed six arrivals and no attributed read. A missing read can reflect measurement limits. Blank CSV cells mean unavailable or inapplicable. Zero is an observed count.
- **What remains unknown.** The direct PS5 attempt was unobserved after discovery. No specific field has been established as the cause. The assistant declined to record and reverse engineer authenticated invitation contents to reproduce admission, or to extract, forge, substitute or replay security material. There is no byte-level comparison of the two session negotiations. This is a boundary on the assistance provided, without a legal or terms-of-service conclusion.
- **Next step.** Reproduce A with fresh discovery, compare B and then vary one supported setting at a time. Check client routing if there is no direct traffic and host read and admission markers if it arrives. Ask maintainers about a supported LAN interoperability interface. Require matching player counts on all devices before a separate gameplay test. Publish only aggregate results and synthetic fixtures.
