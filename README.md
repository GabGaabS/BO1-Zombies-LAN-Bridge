# BO1 Zombies LAN Bridge

**PC ↔ PS5 · Kino der Toten · Expérimental / Experimental · 26 décembre 2026**

[Résultats et blocages](docs/RESULTATS.md) · [Mesures CSV](docs/mesures-udp.csv) · [Carnet complet](docs/lan-crossplay.md) · [English](#english) · [Reproduire / Reproduce](docs/REPRODUCE.md)

## Français

**La PS5 voit le salon du PC. Elle n’a jamais rejoint le groupe.** À la sélection, la console affiche « La session de jeu n’est plus disponible ». Les deux joueurs visibles à 2/4 étaient sur PC, réunis par invitation Amis en mode connecté. Aucune manche commune PC–PS5 n’a été validée.

Sur Plutonium T5 Co-Op r5417, les essais montrent trois situations distinctes.

| Parcours | Ce que la mesure établit |
| --- | --- |
| [PC invité via Amis](docs/lan-crossplay.md#comparer-une-invitation-amis-avec-lessai-ps5) | Demande de place, admission et 2/4 sur les deux écrans. |
| [PC en LAN vers hôte connecté](docs/lan-crossplay.md#test-pc-vers-pc-sur-le-salon-connecté) | La fiche PC d’origine apparaît. Après confirmation, aucun datagramme UDP direct supplémentaire entre les deux IPv4 surveillées. L’hôte reste à 1/4. |
| [PS5 via relais vers ce type d’hôte](docs/lan-crossplay.md#t5zr-amis) | Sept lectures attribuées au jeu et sept retours. Le relais relève `bad_security_id`. Le groupe reste à 2/4. |

Le prototype traduit la **découverte LAN**. Il ne traduit ni l’authentification ni le trafic d’une manche. [Le bilan](docs/RESULTATS.md) détaille les essais en LAN isolé, les hypothèses encore ouvertes, les analyses refusées et le prochain test. Le mod de sauvegarde T5 Zombies Resume est indépendant.

## English

**The PS5 can list a live PC lobby but has never joined it.** Selecting it returns a session unavailable error. The two players at 2/4 were both PCs using an online Friends invitation. No shared PC–PS5 round has been verified.

In the r5417 trial with an unmodified PC listing, both PCs saw discovery traffic. Neither measured any additional direct UDP between the two private addresses after confirmation. A separate relayed PS5 trial reached the connected game, which read seven messages and replied seven times. The relay classified at least one reply as `bad_security_id`. The two failure points are different. The bridge translates LAN discovery only.

[Findings, boundaries and next steps](docs/RESULTATS.md#english) · [Reproduction guide](docs/REPRODUCE.md) · [UDP ports](docs/PORTS.md) · [Earlier tests](docs/EARLIER-TESTS.md#english) · [Initial prototype](docs/lan-bridge-prototype.md)

## Contrôles hors jeu / Offline checks

Python 3.10+ · Bibliothèque standard / Standard library

```powershell
python -B -m tools.lan_bridge.party_codec --demo
python -B tools/lan_bridge/session.py --party-demo
python -B -m unittest discover -s tests/lan_bridge -q
```

Les démos utilisent des données fictives. Certains tests ouvrent des sockets UDP locales temporaires. Pour jouer, il faut sa propre installation de BO1 et Plutonium sur chaque PC. Les essais PC en jeu utilisent Windows.

The demos use synthetic inputs. Some tests use temporary local UDP sockets. Live PC trials require Windows and your own BO1 and Plutonium installation.

## Sources

| Point de départ / Entry point | Usage |
| --- | --- |
| [Kino-LAN.cmd](Kino-LAN.cmd) · [Kino-Party.cmd](Kino-Party.cmd) · [lan_menu](tools/lan_bridge/lan_menu) | Salon isolé et menu généré / Isolated lobby and generated menu |
| [Kino-PC.cmd](Kino-PC.cmd) · [connected_pc.py](tools/lan_bridge/connected_pc.py) | Fiche native vers le PC invité / Native listing to PC guest |
| [LAN-Amis.cmd](LAN-Amis.cmd) · [connected_party.py](tools/lan_bridge/connected_party.py) | Essai depuis le groupe connecté / Connected party trial |
| [party_codec.py](tools/lan_bridge/party_codec.py) · [party_link.py](tools/lan_bridge/party_link.py) · [private_lobby.py](tools/lan_bridge/private_lobby.py) | Découverte, relais et classification / Discovery, relay and classification |
| [Measure-KinoPair.ps1](tools/Measure-KinoPair.ps1) · [receive_observer.cpp](tools/lan_bridge/receive_observer.cpp) · [observe_invitation.py](tools/lan_bridge/observe_invitation.py) | Compteurs réseau et lectures / Network counters and application reads |
| [package.py](tools/lan_bridge/package.py) · [tests Python et C++](tests/lan_bridge) · [tests PowerShell](tests/installer) | Archive de diagnostic et tests / Diagnostic archive and tests |

**Confidentialité.** Utiliser un LAN privé de confiance. Certaines options de diagnostic créent des fichiers locaux sensibles. Les outils facultatifs de transfert de journaux sont exclus du paquet de diagnostic. [Partager un résultat](https://github.com/GabGaabS/BO1-Zombies-LAN-Bridge/issues/new?template=lan-result.md) avec les versions, les étapes et les compteurs anonymisés uniquement.

**Privacy.** Use a trusted private LAN. Some diagnostics create sensitive local files. Optional log transfer helpers are excluded from the diagnostic archive. [Report results](https://github.com/GabGaabS/BO1-Zombies-LAN-Bridge/issues/new?template=lan-result.md) with versions, steps and anonymized counts only. Keep logs, traces, addresses, identities, session data and game assets private.

## Notices

La [version initiale du dépôt](https://github.com/GabGaabS/BO1-Zombies-LAN-Bridge/tree/49c0259646020c1ab3372d66f4e401dd6985cbc2) conserve sa notice [MIT](LICENSE). Les sources et notes importées de [T5 Zombies Resume](https://github.com/GabGaabS/T5-Zombies-Resume) conservent leur notice [MITNC-1.0](LICENSE-MITNC).

The original snapshot retains its MIT notice. The imported T5 Zombies Resume materials retain their separate MITNC-1.0 notice.
