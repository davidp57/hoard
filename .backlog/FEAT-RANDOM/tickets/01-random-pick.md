# BL-156 — Choix aléatoire dans la liste

Status: 🧑 waiting-human

## Quoi

- [x] Bouton 🎲 dans la barre de tri, ligne « 🎲 Choix aléatoire » dans le menu de la liste et dans celui du lecteur.
- [x] Manette : X dans la liste, pour les deux profils ; L1 + X marque vu / non vu dans le profil standard. Carte des boutons à jour.
- [x] La vidéo tirée s'ouvre comme avec A, lecteur du casque compris. Depuis le lecteur, elle remplace la vidéo en cours.
- [x] Le tirage porte sur les vidéos affichées : filtre par tag et recherche respectés, sous-dossiers exclus, vidéo en cours exclue.

## Règle de tirage

- Les vidéos sont classées de la plus anciennement vue à la plus récemment vue. Le poids est le cube de la distance à la fin du classement.
- Sur 69 vidéos (la taille de `[[_keep`), la moitié la plus ancienne sort environ 94 fois sur 100, et le quart le plus récent moins d'une fois sur 100.
- Jamais vue, ou marquée non vue : comptée comme la plus ancienne. À égalité, l'ordre est tiré au sort.
- Une vidéo tirée ou lue compte aussitôt comme vue, sans attendre que la liste soit relue.

## Trouvé en chemin

X dans la liste ne faisait rien depuis BL-003 : l'action `toggle_watched` de la manette exigeait un fichier ouvert. Corrigé ici, puisque L1 + X s'appuie dessus.

## Tests

`tests/test_random_pick.py` : fréquences du tirage avec un générateur à graine fixe, égalités, listes d'une vidéo ou vide, date retenue pour une entrée.

Vérifié dans Chromium avec une manette simulée (deux profils), son coupé : X, L1 + X, menus, filtre, recherche, barre de tri étroite.

Reste : l'essai de David, sur Firefox et avec une vraie manette (Frame compris).
