# UDP ports / Ports UDP

[Reproduce / Reproduire](REPRODUCE.md) · [Report a finding / Partager un résultat](https://github.com/GabGaabS/BO1-Zombies-LAN-Bridge/issues/new?template=lan-result.md)

## Français

**Question ouverte.** Le client T5 répond-il depuis un port différent de celui qui a reçu la demande de session ? Les mesures précédentes ne permettaient pas de le dire. Le [comportement de Winsock pour UDP connecté](https://learn.microsoft.com/fr-fr/windows/win32/api/winsock2/nf-winsock2-connect) explique la limite de notre ancien relais.

### Parcours observé

1. **Découverte.** Sur UDP 17476, le relais valide les 20 octets de la recherche console. Il en extrait la demande de groupe `2getinfo xxx` de 16 octets pour le port de jeu 28964 du profil PC.
2. **Fiche.** Une fiche de 293 octets fournie par le PC en 3141 a donné une annonce de 260 octets en 3145. Le format d’adresse passe de 25 à 37 octets. L’invitation du jeu reste opaque. La liste PS5 affiche le salon à 1/4. Cette conversion concerne la découverte.
3. **Sélection.** La passerelle vérifie que le contrôle d’adresse de 29 octets désigne le bon pair et le bon port temporaire. Après la réponse d’adresse, six demandes de session identiques arrivent. Ces demandes de 16 octets sont distinctes de la requête de découverte de même longueur.
4. **Session.** Lors des deux essais en boucle locale, le relais a transmis une puis six demandes au port 3074. Aucune réponse observée sur le socket connecté en 15 secondes. Le journal montrait `direct_received`, également produit par la vérification du profil. Aucune demande `joinParty` ni admission identifiée. Le refus `bad_security_id` vu dans un autre essai en mode connecté ne permet pas de conclure ici.

### Ce que montrent les fichiers PC

Dans la version de T5 étudiée avec REA et Ghidra, l’initialisation cherche un port libre et peut avancer d’un port à la fois sur 100 candidats. Les fonctions d’envoi et de réception étudiées lisent le même champ du socket. Cela ne démontre pas qu’un seul socket traite tout le trafic. Le lanceur Plutonium intervient aussi dans le choix du transport.

Le profil de test fixe le port de jeu à 28964. Les journaux du PC indiquent 3074 pour la session. Une vérification des ports UDP du processus après les essais a retrouvé uniquement ces deux ports. Une observation après coup ne permet pas d’exclure une ouverture temporaire.

### Nouveau contrôle

Le relais de test utilise désormais un socket UDP non connecté sur la boucle locale avec un port temporaire conservé pendant l’essai. Seul le port 3074 de la boucle locale peut fournir une réponse à transmettre. Les autres sources sont comptées et ignorées. Aucune recherche active de ports. Aucun changement de destination automatique.

## English

**Open question.** Does T5 reply from another source port? The previous measurements could not tell. [Winsock documentation for connected UDP](https://learn.microsoft.com/en-us/windows/win32/api/winsock2/nf-winsock2-connect) explains why the old relay could miss these datagrams.

1. **Discovery.** The bridge validates the 20-byte console search on UDP 17476 and extracts a 16-byte `2getinfo xxx` party query for the PC game port 28964.
2. **Listing.** A 293-byte protocol 3141 listing from the PC produced a 260-byte protocol 3145 discovery reply. The experimental address layout expands from 25 to 37 bytes. The game-issued invitation stays opaque. The PS5 showed 1/4.
3. **Selection.** After a 29-byte address check targeting the expected peer and temporary port, the console sent six identical 16-byte session requests. Their size happens to match the earlier discovery query. They serve different purposes.
4. **Session.** One request was forwarded to loopback port 3074 in one trial and six in the next. Neither connected socket received a reply within 15 seconds. The host log marker `direct_received` is also consistent with the profile check. No `joinParty` or admission marker was observed. An earlier online trial returned `bad_security_id` under different conditions.

Static analysis of the PC game with REA and Ghidra identified a startup routine that can try 100 successive port candidates. The send and receive functions examined use the same socket field. Other sockets or launcher-specific routing remain possible. A later check of the game process showed only the session port 3074 and the configured game port 28964. This snapshot cannot exclude temporary bindings.

The new relay uses one unconnected UDP socket bound to a temporary loopback port for the attempt. Only the expected loopback endpoint on 3074 can supply a reply for forwarding. Other sources are counted and dropped. There is no port scan or automatic retargeting.

## Counters / Compteurs

| Field / Champ | English | Français |
| --- | --- | --- |
| `host_received` | Datagrams received from the expected endpoint, including rejected replies | Retours du point prévu, y compris les réponses écartées |
| `host_other_port`, `other_ports` | Count and source port groups on the loopback socket | Total et groupes de ports source sur la boucle locale |
| `lan_returns` | Datagrams from the PC LAN address to the advertised relay port | Messages de l’adresse LAN du PC vers le port annoncé |
| `initial_retries`, `forwarded_retries` | Client retries observed and forwarded before any reply | Répétitions reçues et transmises avant la première réponse |
| `local_udp_error` | Local socket reset or refusal | Réinitialisation ou refus signalé par le système |
| `first_reply_not_forwarded` | First expected-source reply failed validation or exceeded the time limit | Premier retour du port prévu écarté ou arrivé trop tard |

**EN** · Source port labels cover 3074–3173, 28960 and 28964. Other numbers are grouped as `other`. An unexpected datagram does not establish process ownership. The relay can observe only its two sockets. A zero count cannot prove the game received or discarded a request. Tests with temporary UDP sockets confirm that a response from a second port is counted and never forwarded. In a later [PS5 trial](RESULTATS.md), neither monitored socket saw an alternate reply in the 15-second window.

**FR** · Les compteurs distinguent 3074 à 3173, 28960 et 28964. Les autres valeurs sont regroupées dans `other`. Un retour inattendu ne prouve pas quel processus l’a envoyé. Le relais observe uniquement ses deux sockets. Un compteur nul ne permet pas de conclure que le jeu a lu ou rejeté la demande. Sur des sockets UDP temporaires, le test local confirme qu’un second port est compté sans transmission à la console. Dans un [essai PS5 ultérieur](RESULTATS.md), aucun retour alternatif n’a atteint les deux sockets surveillés en 15 secondes.
