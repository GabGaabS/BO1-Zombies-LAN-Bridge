# BO1 Zombies LAN Bridge

**PC ↔ PS5 · Kino der Toten · Experimental / Expérimental**

[Français](#français) · [English](#english) · [Reproduce / Reproduire](docs/REPRODUCE.md) · [Share results / Publier un résultat](https://github.com/GabGaabS/BO1-Zombies-LAN-Bridge/issues/new?template=lan-result.md)

## Français

**La PS5 affiche le vrai salon du PC à 1/4. Après sélection, elle indique « La session de jeu n’est plus disponible ».** Aucune entrée à 2/4 entre PC et console ni manche commune n’a été confirmée. Le 2/4 obtenu entre deux PC concernait une invitation Plutonium en ligne.

Le dépôt contient le générateur du menu de test, le lanceur du profil isolé, le traducteur de découverte, le relais UDP et leurs tests. Il faut sa propre installation de BO1 et Plutonium pour l’essai en jeu. Le mod de sauvegarde est indépendant.

**Si vous avancez, [publiez votre résultat dans une issue](https://github.com/GabGaabS/BO1-Zombies-LAN-Bridge/issues/new?template=lan-result.md)** avec les étapes, les versions et les compteurs anonymisés. Un échec reproductible est utile. Pour un correctif, ouvrez aussi une pull request avec un test synthétique. Gardez privés les journaux, captures, adresses, identifiants, fichiers du jeu et données de session.

[Protocole de test](docs/REPRODUCE.md) · [Analyse des ports](docs/PORTS.md) · [Essais antérieurs](docs/EARLIER-TESTS.md#français)

## English

**The PS5 lists the live PC lobby at 1/4. Selecting it returns a session unavailable error.** No PC–console admission or shared round has been confirmed. Two PCs reached 2/4 through an online Plutonium invitation.

This repository contains the original test menu generator, isolated profile launcher, discovery translator, UDP relay and tests. The live test requires your own BO1 and Plutonium installation. The save/resume mod is a separate project.

**If you get further, please [publish your result in an issue](https://github.com/GabGaabS/BO1-Zombies-LAN-Bridge/issues/new?template=lan-result.md)** with steps, versions and anonymized counters. Reproducible negative results are welcome. For a fix, please also open a pull request with a synthetic test. Keep logs, captures, addresses, identifiers, game files and session data private.

[Reproduction guide](docs/REPRODUCE.md) · [Port analysis](docs/PORTS.md) · [Earlier tests](docs/EARLIER-TESTS.md#english)

## Offline checks / Contrôles hors jeu

Python 3.10+ · Standard library / Bibliothèque standard

```powershell
python -B tools/lan_bridge/session.py --party-demo
python -B -m unittest discover -s tests/lan_bridge -q
```

The demo uses synthetic inputs and stops before session negotiation. Some tests use temporary UDP sockets on the local machine. The live procedure is Windows-specific.

La démonstration utilise des données fictives et s’arrête avant la négociation. Certains tests utilisent des ports UDP temporaires sur la machine locale. La procédure en jeu nécessite Windows.

## Results / Résultats

PC T5 Co-Op r5369 · PS5 73.7.2 · Kino der Toten · 15 s per trial / par essai

| Trial / Essai | Requests received / Reçues | Forwarded to PC / Transmises | Replies observed / Retours observés | Players / Joueurs |
| --- | ---: | ---: | ---: | ---: |
| `--console-loopback` | 6 | 1 | 0 | 1/4 |
| `--console-loopback-retries` | 6 | 6 | 0 | 1/4 |

Each request was 16 bytes. The old connected socket could only observe replies from the expected endpoint. The new port counters have passed local tests. A live PS5 run with these counters is pending.

Chaque demande faisait 16 octets. L’ancien socket connecté ne voyait que les retours du point de terminaison prévu. Les nouveaux compteurs de ports ont passé les tests locaux. Leur vérification avec une PS5 reste à faire.

## Source

| File / Fichier | Role / Rôle |
| --- | --- |
| [run.py](tools/lan_bridge/lan_menu/run.py) · [build.py](tools/lan_bridge/lan_menu/build.py) | Isolated PC lobby and menu / Salon et menu isolés |
| [select_host.py](tools/lan_bridge/lan_menu/select_host.py) | Verify the host and serve one listing / Vérifier l’hôte et servir une fiche |
| [party_codec.py](tools/lan_bridge/party_codec.py) | Translate the search and listing / Traduire la recherche et la fiche |
| [party_link.py](tools/lan_bridge/party_link.py) | Check the address and classify outcomes / Vérifier l’adresse et classer les résultats |
| [private_lobby.py](tools/lan_bridge/private_lobby.py) | Bounded UDP relay / Relais UDP temporaire |
| [tests](tests/lan_bridge) | Synthetic messages and local sockets / Messages fictifs et sockets locaux |

[MIT](LICENSE) · [T5 Zombies Resume](https://github.com/GabGaabS/T5-Zombies-Resume)
