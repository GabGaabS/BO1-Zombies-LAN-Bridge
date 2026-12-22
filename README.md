# Black Ops Zombies sur PS5 et Plutonium T5

La passerelle permet à la PS5 de voir dans sa liste LAN un salon de test hébergé sur un PC Plutonium T5. **L’entrée dans le salon reste à résoudre.** La méthode décrite ici couvre la découverte du salon dans le premier Black Ops. Le cross-play en partie reste expérimental.

## Séparer les trois étapes

| Étape | Critère de réussite |
| --- | --- |
| Découverte | La console affiche la bonne carte, le mode et l’occupation annoncée. |
| Admission | La console et le PC affichent les deux joueurs dans le même salon avant le lancement. |
| Partie | Les deux joueurs voient les mêmes actions et passent ensemble à la manche suivante. |

Une annonce peut faire apparaître un salon même si l’hôte refuse la connexion. Il faut donc valider chaque étape sur les deux écrans.

## Construire une annonce visible

1. **Choisir l’hôte.** Pour jouer avec des amis PC, partir du salon privé Zombies ouvert dans le client connecté. Le [guide Plutonium pour T5](https://plutonium.pw/docs/custom-games/#t5) décrit les invitations depuis ce salon. Pour isoler le comportement d’un serveur dédié, utiliser un essai séparé.
2. **Attendre la recherche de la console.** Vérifier qu’elle vient de l’appareil prévu sur le réseau local. Regrouper les recherches rapprochées et limiter les réponses. Recontrôler l’hôte juste avant de répondre.
3. **Préparer la fiche.** Employer le format de découverte de la console. Décrire le salon avec un nom de test, la carte, le mode et les places confirmées. La passerelle ne change pas la version du jeu sur le PC.
4. **Indiquer une destination réelle.** Si un relais est utilisé, ouvrir son point de réception sur le réseau local avant de l’annoncer. En accès direct, vérifier que le port annoncé appartient toujours au client du jeu.
5. **Calculer la somme de contrôle.** Additionner les mots en ordre réseau selon le principe du complément à un de la [RFC 1071](https://www.rfc-editor.org/rfc/rfc1071). Exclure le préfixe de direction et le contrôle final. Pour une longueur impaire, placer le dernier octet isolé dans la partie basse du dernier mot. Le zéro d’alignement sert uniquement au calcul. Ajouter le contrôle après avoir finalisé la fiche.
6. **Répondre en diffusion locale dirigée.** Utiliser le sous-réseau de l’interface qui dessert la console. Vérifier le résultat dans la liste LAN. Un appareil tiers qui reçoit la diffusion confirme uniquement le trajet jusqu’à lui.

Les [travaux sur la découverte dans Black Ops II](https://github.com/Arturox4/bo2-ps5-crossplay-research/blob/main/docs/FINDINGS.md#41-game-discovery) ont orienté les essais de diffusion et d’annonce de l’adresse. La gestion du dernier octet ci-dessus concerne Black Ops Zombies.

## Choisir où héberger le salon

**PC hôte avec Amis.** Démarrer Plutonium en ligne et rester dans le salon privé Zombies avant la première manche. Le [mode LAN de Plutonium](https://plutonium.pw/docs/game-features/command-line/lan/) désactive les services du compte. Laisser le jeu gérer les invitations et faire tourner la passerelle dans un processus séparé. Pour le premier essai, garder le profil standard sans charger de mod de menu. Plutonium [vérifie le mod actif à la connexion](https://plutonium.pw/docs/changelog/#r4837).

**Serveur dédié et Debian.** Un serveur de jeu dédié est une autre cible d’essai. Debian peut observer les diffusions sur le même réseau ou héberger le relais. La recherche vise directement une [adresse de diffusion IPv4](https://www.rfc-editor.org/rfc/rfc919.html) sans résoudre de nom. Changer les DNS de la console ne redirige donc pas cette recherche vers un serveur distant. Vérifier séparément si le dédié répond aux demandes de session et si un client peut effectivement le rejoindre.

## Vérifier l’entrée dans le salon

Garder le PC dans le salon privé sans lancer la carte. Comparer un accès direct et un relais limité aux deux appareils. Dans le second cas, vérifier les deux extrémités avant de confirmer l’adresse du relais, puis transporter les messages intacts dans les deux sens. Garder la même adresse de retour pendant l’essai. Arrêter si l’hôte change ou quitte le salon.

Vérifier séparément que la console sélectionne le salon, que le client PC répond et que les deux jeux acceptent la session. Si l’un des jeux répète la même demande, vérifier les diagnostics officiels avant d’attribuer l’échec à une version ou à un réglage. Ne pas inventer d’identité ni de données d’authentification.

### Comparer les trajets

1. Essayer une annonce qui désigne directement le port du jeu hôte. Dès la sélection, la passerelle ne voit plus les échanges entre les jeux.
2. Pour isoler le rôle de l’adressage, comparer un relais qui contacte le jeu sur la boucle locale avec un relais qui réutilise le même port et la même adresse privée du PC dans les deux sens. Garder la carte et l’occupation inchangées. Ne transmettre que les messages des deux extrémités prévues et les laisser intacts.
3. Comparer les étapes visibles et les seules catégories de diagnostic que le jeu fournit. Un journal silencieux ne permet pas de dire si la demande a été examinée. Une différence de séquence mérite une vérification sur les deux écrans.
4. Refaire le contrôle avec un ami PC déjà présent dans le salon. Confirmer l’occupation affichée avant de générer la nouvelle fiche. Les places d’une ancienne sauvegarde et le statut en ligne d’un ami ne permettent pas de compter les joueurs présents.

Ces contrôles sont expérimentaux. La [fiche PlayStation](https://store.playstation.com/fr-fr/concept/10017657) annonce le jeu entre générations PlayStation et exclut la prise en charge du multijoueur avec les autres plateformes.

## Valider le mod côté hôte

Après une partie commune réussie sans mod, installer [T5 Zombies Resume](https://github.com/GabGaabS/T5-Zombies-Resume) sur l’hôte uniquement. Vérifier les effets partagés des bonus, puis la sauvegarde en fin de manche et la reprise avec les deux joueurs. Chacun doit retrouver son propre équipement et son score, même si l’ordre de connexion change. Un invité dont le jeu ne fournit pas d’identité stable doit laisser les emplacements sauvegardés intacts.

## Confidentialité

Les essais se font sur un réseau privé avec des appareils autorisés. Ce dépôt contient uniquement la méthode. Les captures, journaux, paramètres locaux, identifiants, mesures et fichiers de session en sont exclus. Aucune version prête à installer n’est proposée tant que la partie commune reste à valider.
