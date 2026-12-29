# Hoard — Guide utilisateur

## Présentation

Hoard est un navigateur de fichiers média accessible depuis un navigateur web. Il est conçu pour parcourir un disque réseau (NAS), lire des vidéos, visionner des images et archives BD, lire des fichiers audio et des PDF directement dans le navigateur, et se souvenir de là où tu t'es arrêté.

---

## Interface principale

L'interface est divisée en deux zones :

- **À gauche (ou en plein écran sur mobile) :** le navigateur de fichiers
- **À droite (ou en overlay plein écran sur mobile) :** le player vidéo

### Navigateur de fichiers

Le navigateur affiche le contenu d'un dossier. Un **fil d'Ariane** en haut permet de remonter dans l'arborescence. Le bouton **🏠** ramène à l'écran d'accueil.

### Écran d'accueil et dossiers home

Si aucun dossier home n'est configuré, le navigateur s'ouvre directement sur la racine `MEDIA_ROOT`. Si des dossiers home sont définis (via **Paramètres → Dossiers home**), l'appui sur **🏠** affiche un écran de sélection listant chaque dossier home nommé. Clique sur l'un d'eux pour y naviguer directement.

Chaque fichier ou dossier est affiché avec :

- Son nom
- Une **icône d'état** de lecture (pour les fichiers vidéo) :
  - Fond neutre → **non vu**
  - Fond jaune + barre de progression + pourcentage → **en cours**
  - Fond vert → **vu** (≥ 90 % regardé)

### Tri de la liste

La barre de tri propose cinq critères, chacun inversable avec le bouton **↓ / ↑** :

| Critère | Ce qu'il classe |
|---------|-----------------|
| **Date** | Date du fichier ou du dossier sur le disque (utile pour voir les nouveautés arrivées) |
| **Nom** | Ordre alphabétique |
| **Taille** | Taille du fichier |
| **État** | Non vu, puis en cours, puis vu |
| **Vu** | Date du dernier visionnage |

Le tri **Vu** répond à « qu'ai-je regardé en dernier ». Un dossier prend la date du média le plus récemment regardé **n'importe où en dessous de lui**, même à plusieurs niveaux de profondeur : reprendre une vidéo enfouie dans un sous-dossier fait remonter tout le dossier parent en tête de liste. Les entrées jamais ouvertes n'ont pas de date de visionnage : elles sont regroupées en fin de liste, classées entre elles par date de fichier.

Le tri est **mémorisé** : le critère et le sens choisis dans la barre sont enregistrés côté serveur et réappliqués à la réouverture de l'application, y compris depuis un autre appareil. **Paramètres → Tri de la liste** affiche le tri en cours et permet de le changer sans passer par la barre.

### Choix aléatoire

Le bouton **🎲** de la barre de tri lance une vidéo de la liste au hasard. Plus une vidéo a été vue il y a longtemps, plus elle a de chances de sortir ; une vidéo jamais vue, ou marquée non vue, compte comme la plus ancienne. Dans un dossier d'environ 70 vidéos, la moitié la plus ancienne sort environ 94 fois sur 100, et le quart vu le plus récemment moins d'une fois sur 100.

Le tirage porte sur les vidéos affichées : il suit le filtre par tag et la recherche, sans entrer dans les sous-dossiers. À la manette, appuie sur **X** dans la liste, ou choisis **🎲 Choix aléatoire** dans le menu contextuel. La ligne y est aussi pendant la lecture, pour passer à une autre vidéo.

### Recherche

Un champ **🔍** est disponible dans la barre de tri. La recherche est insensible à la casse et récursive dans le dossier courant. Le résultat remplace la liste ; effacer le champ (ou appuyer sur ✕) revient à la navigation normale.

### Tags et filtrage par tag

Chaque fichier ou dossier peut porter des **tags texte libres** (ex : `excellent`, `à finir`). Les tags sont stockés en SQLite et affichés comme badges colorés dans la liste.
Pendant qu'une vidéo se lit à côté de la liste, les badges de chaque ligne disparaissent pour garder des lignes compactes ; la barre de filtrage et la fenêtre 🏷 restent.

| Action | Comment |
|--------|---------|
| Ajouter / retirer un tag | Clique sur le bouton **🏷** à côté de l'entrée |
| Filtrer la liste par tag | Clique sur un badge dans la **barre de filtrage par tag** sous la barre de tri |
| Effacer le filtre | Re-clique sur le même badge ou navigue vers un autre dossier |

La barre de filtrage apparaît automatiquement dès qu'un dossier contient au moins un fichier taggé.
| **▶ Lire** | Ouvre la vidéo dans le player |
| **🏷 Tags** | Ouvre le modal de gestion des tags |
| **📁 Déplacer** | Ouvre le modal de déplacement (dossiers épinglés + sélecteur libre) |
| **✏ Renommer** | Ouvre la fenêtre de renommage (touche `R`) |
| **🗑 Supprimer** | Supprime le fichier après confirmation |

### Déplacer vers un dossier quelconque

Le modal de déplacement propose deux modes :

- **Dossiers épinglés** : déplacement rapide vers un dossier prédéfini.
- **📂 Parcourir…** : ouvre un sélecteur qui parcourt toute l'arborescence pour choisir n'importe quel dossier de destination.

### Un fichier du même nom existe déjà à destination

Hoard ne remplace jamais un fichier sans le demander. Si le dossier de destination
contient déjà un fichier portant le même nom, une fenêtre s'ouvre et propose deux
choix :

- **Écraser** : le fichier déplacé remplace définitivement celui qui s'y trouvait
  et reprend sa place dans la liste — progression, tags et segments suivent le
  fichier déplacé.
- **Annuler** : rien ne bouge.

La fenêtre s'utilise aussi bien à la manette (D-pad ↑/↓ pour choisir, **A** pour
valider, **B** pour annuler) qu'au clavier (↑/↓, `Entrée`, `Échap`). Le curseur
démarre sur **Annuler** : écraser est définitif, ça doit être un choix.

Un **dossier** déjà présent à destination ne peut pas être remplacé — Hoard le
signale et laisse tout en place.

---

## Lecteurs alternatifs

En plus des vidéos, Hoard peut ouvrir directement plusieurs types de fichiers :

### Images

Les fichiers JPG, PNG, GIF, WEBP, BMP, TIFF et AVIF s'ouvrent dans une visionneuse intégrée.

- **← / →** (clavier ou boutons) : image précédente / suivante dans le dossier
- **Bouton ▣** : bascule entre affichage ajusté à la largeur et plein écran
- **✕** : ferme la visionneuse

### Galeries (dossiers d'images)

Un dossier qui contient plusieurs images (plus de 3) et aucune vidéo est traité comme
une **galerie** : il apparaît dans la liste comme un média unique (icône 🖼️, barre de
progression, état vu / en cours / non vu), et l'ouvrir affiche directement la première
image au lieu de la liste des fichiers.

- On lit les images les unes après les autres ; la position est sauvegardée et reprise
  à la réouverture, comme pour une vidéo.
- Une galerie est un seul dossier d'images. Un dossier qui **contient des sous-dossiers** reste navigable et affiche chaque sous-dossier comme sa propre galerie (un dossier d'albums s'ouvre donc comme une liste de galeries, pas comme une seule séquence géante).
- Une **barre de vignettes** sous l'image sert de navigation : clique une vignette pour
  y sauter directement.
- **Zoom** : molette de la souris (zoom centré sur le curseur), clic-glisser pour te
  déplacer, double-clic pour basculer zoom ↔ ajusté. Au clavier : `+` / `-` pour
  zoomer, `0` pour réinitialiser, et les flèches déplacent l'image quand on est zoomé
  (sinon elles passent à l'image précédente / suivante). À la manette : stick gauche
  pour déplacer, stick droit ↕ pour zoomer.
- À la souris (ordinateur), survole une vignette pour faire apparaître ✕ (supprimer
  cette image) et › (déplacer cette image). Au clavier/à la manette, supprimer/déplacer
  agit sur la **galerie entière** (comme un film), et `W` la marque vue / non vue.
- Un fichier non-image égaré dans la galerie (PDF, texte…) reste accessible comme
  **passager** : il garde sa place dans la séquence avec un aperçu.

### Archives BD/manga (.cbz, .zip, .cbr)

Les archives d'images sont aussi des galeries : elles s'ouvrent page à page dans la
même visionneuse, avec la barre de vignettes.

- Navigation identique à la visionneuse d'images (← / →)
- La page courante est sauvegardée pour reprendre là où tu t'es arrêté
- `.cbr` nécessite que `unrar-free` soit installé sur le serveur

### PDF

Les fichiers PDF sont rendus directement dans le navigateur via PDF.js.

- **← / →** : page précédente / suivante
- **− / +** : dézoomer / zoomer
- **Bouton ▣** : bascule entre ajustement à la largeur et taille originale
- La page courante est sauvegardée

### Audio (.mp3, .flac, .ogg, .m4a, .aac, .wav, .opus)

Les fichiers audio s'ouvrent dans un lecteur minimaliste.

- Barre de progression cliquable
- Boutons ◀◀ / ▶ / ▶▶ (seek ±10 s, lecture/pause)
- La position est sauvegardée

### Suivi de progression

L'état **vu / en cours / non vu** fonctionne pour tous les types de médias, pas seulement les vidéos. Le pourcentage est calculé sur la même base (position / durée pour vidéo et audio ; page / total pour PDF et archives).

L'état peut aussi être **posé à la main**, sans ouvrir le fichier — voir *Marquer vu / non vu sans ouvrir le fichier*.

---

## Player vidéo

### Contrôles

| Élément | Rôle |
|---------|------|
| **Barre de progression** | Indique et contrôle la position dans la vidéo |
| **⏮ / ⏭** | Seek moyen (30 s par défaut, configurable) |
| **◀◀ / ▶▶** | Seek court (10 s par défaut, configurable) |
| **▶ / ⏸** | Lecture / Pause |
| **🔊** | Muet/son |
| **Volume** | Curseur de volume |
| **🐢 / 🐇** | Cycle de vitesse : 0,5× → 1× → 1,5× → 2× (réinitialisé à chaque ouverture) |
| **⛶** | Plein écran |

Quand tu passes en plein écran, Hoard masque automatiquement les contrôles pour maximiser la zone vidéo.

- Sur desktop, bouge la souris ou utilise les raccourcis clavier pour faire réapparaître temporairement les contrôles.
- Sur tactile, seule la zone de tap en bas au centre, près des contrôles, doit afficher ou masquer les contrôles.

### Métadonnées vidéo

Quand un fichier est en cours de lecture, le codec, la résolution, la durée et le bitrate sont affichés sous le titre du fichier (via `ffprobe` côté serveur).

### Reprise automatique

La position est sauvegardée automatiquement toutes les 5 secondes. Lorsque tu ouvres à nouveau un fichier, la lecture reprend là où tu t'es arrêté.

### Détection plus intelligente de la lecture native

Avant de basculer vers le transcodage côté serveur, Hoard vérifie maintenant si le navigateur courant a de bonnes chances de lire le fichier original nativement.

- MP4/H.264/AAC reste la base la plus sûre pour la lecture native.
- Pour les formats plus variables comme HEVC, AV1 ou WebM, Hoard sonde d'abord le support du navigateur quand les métadonnées sont disponibles.
- Si la lecture native n'est pas confirmée, Hoard bascule automatiquement vers le flux transcodé.

### Initial Sweep Pour Les Nouvelles Vidéos

Tu peux configurer un **initial sweep** pour les vidéos qui n'ont **encore aucune progression enregistrée**.

- Une **valeur globale par défaut** est disponible dans **Paramètres → Player**.
- Pendant la lecture, une unique action **départ dossier** permet d'enregistrer la **position actuelle** comme départ par défaut du dossier courant.
- `0` signifie désactivé.
- Une surcharge de dossier prend le pas sur la valeur globale.

Cette règle ne s'applique qu'aux vidéos neuves. Dès qu'un fichier a une progression sauvegardée, Hoard reprend toujours à la vraie position enregistrée.

### Marqueurs IN/OUT (découpe)

Des boutons `[IN` et `OUT]` permettent de définir une zone de lecture restreinte (sans modifier le fichier).
Pour couper vraiment le fichier, marque des segments (I puis O) et lance **« Exporter les segments »** (bouton ✂ *n* de la barre du lecteur, touche E) : ffmpeg écrit la ou les coupes, sans réencoder.

### Rafraîchissement automatique de la liste

La liste de fichiers se met à jour toutes les 30 secondes quand l'onglet est visible, la vidéo en pause et aucune recherche active. Cela permet de voir apparaître de nouveaux fichiers sans recharger la page.

### Vidéos 180° côte à côte (VR)

Une vidéo VR 180° contient deux images accolées, une par œil, chacune déformée pour couvrir un demi-tour d'horizon. Affichée telle quelle, elle est illisible. Le bouton 🥽 du lecteur (ou la touche **V**) redresse l'image et vous laisse regarder autour de vous.

Trois états se succèdent à chaque appui :

| État | Ce que vous voyez | Quand l'utiliser |
|------|-------------------|------------------|
| Désactivé | l'image brute du fichier | vidéo ordinaire |
| **Plat** | une seule vue, redressée, que vous promenez | sur un écran normal — ordinateur, tablette |
| **Côte à côte** | deux vues, une par œil | avec des lunettes XR en mode 3D, qui séparent elles-mêmes les deux images |

Pour regarder autour de vous : **glissez le doigt** sur l'image, **tirez à la souris**, ou maintenez **R2** et poussez le **stick droit** de la manette — sans R2 ce stick fait avancer ou reculer finement la vidéo. La molette de la souris rapproche ou éloigne la vue. **Maj+V** remet le regard au centre.

Tant que le mode VR est actif, le glissement ne fait plus ni avance rapide ni réglage du volume — il sert à regarder. L'avance et le volume restent accessibles au clavier, aux boutons du lecteur et au stick gauche de la manette.

#### Avec des lunettes XR

Le mode côte à côte passe automatiquement en plein écran : c'est le seul affichage qui ait un sens dans des lunettes. Les commandes du lecteur disparaissent pendant ce temps — affichées une seule fois sur une image qui va être coupée en deux, elles tomberaient à moitié dans chaque œil et ne seraient lisibles nulle part. Ce qui sert à piloter, en revanche, est écrit **une fois par œil** et reste donc lisible des deux : les messages du lecteur, le menu **Select** et la carte des boutons. Pilote à la manette ou au clavier ; sortir du mode fait tout revenir.

> **Sauf si l'écran entier est déjà en côte à côte** (voir [Toute l'interface en côte à côte](#toute-linterface-en-côte-à-côte) plus bas) : chaque moitié montre alors une image entière, donc la barre du lecteur, la bulle de volume et l'afficheur du temps restent là, en un exemplaire par œil. Tu gardes la position dans le fichier sous les yeux, ce qui n'est pas le cas autrement.

Quatre réglages, selon tes lunettes et selon ce que tu regardes :

- **Champ de vision de l'écran** (**R2 + stick gauche haut/bas**, la molette à la souris, ou **Paramètres → Player**). C'est le réglage qui décide si la profondeur est juste, et ce n'est pas un zoom malgré les apparences : il faut y mettre l'angle que tes lunettes présentent **réellement** à un œil. Trop grand, le monde paraît géant et lointain, et un objet qui s'approche enfle démesurément pendant que tes yeux disent qu'il est loin ; trop petit, la scène rétrécit et le relief s'exagère. Des lunettes XR tournent autour de **45°**, qui est le défaut. Règle-le une fois sur une vidéo 180° en cherchant le point où la scène paraît naturelle, et reporte la valeur dans les paramètres. Attention au compromis : plus la valeur est petite, plus la profondeur est juste — et moins tu vois de la scène à la fois. Les deux vont ensemble et il n'y a pas moyen de les séparer.
- **Image étirée ou non** (touche **B** au clavier, **L2** à la manette, ou le menu de la manette). **Par défaut Hoard le devine** à la forme de l'image : pour obtenir la 3D, des lunettes comme les Viture Beast demandent une sortie deux fois plus large que la normale — du 3840×1080 — et sur une image de cette forme chaque moitié est déjà aux bonnes proportions, donc rien n'est réétiré. Sur un affichage ordinaire, à l'inverse, chaque moitié est réétirée sur toute la largeur. Hoard annonce ce qu'il a deviné par un message au moment où le mode s'active. Si l'image te paraît quand même écrasée ou étirée du double en hauteur, change le réglage — l'effet se voit immédiatement, et ton choix l'emporte toujours sur la devinette. Le raccourci fait le tour des trois états : automatique, étirée, non étirée.
- **Convergence** (**R2 + stick gauche ←/→**, le D-pad pour le pas à pas, ou le menu de la manette). C'est l'angle dont on écarte ou rapproche les deux points de vue : ça change la distance à laquelle ton cerveau place la scène. À laisser à zéro, où les deux images sont exactement telles que les caméras les ont prises — ce qui est correct pour un fichier bien tourné. Si un fichier particulier te fatigue les yeux, c'est qu'il a été tourné avec un écartement de caméras qui ne te va pas, ou remonté de travers. Le stick est proportionnel : une pichenette ajuste, une poussée à fond traverse la plage en deux secondes. **Plus le champ de vision est serré, plus il faut corriger** — l'image est plus agrandie, donc le désalignement aussi. La plage va jusqu'à ±8°, assez pour que ce soit ton œil qui décide et non la borne. **La valeur est retenue pour ce fichier-là**, pas pour les autres : la gêne vient du tournage, un fichier mal monté ne doit pas contaminer le reste.
- **Vue élargie** (menu **Select** pendant la lecture, ou **Paramètres → Player**). La réponse au compromis ci-dessus, dans la mesure où il y en a une. Plutôt que de comprimer toute l'image pour voir plus large, on ne comprime que **vers les bords** : le centre garde son échelle, donc sa profondeur juste, et les côtés vont chercher plus de scène. La valeur dit de combien le bord va plus loin — **+40 %** montre 40 % d'angle en plus sur les côtés. Le prix se paie là où ça comprime : le relief s'y aplatit et les lignes droites s'y incurvent, d'autant plus que la valeur monte. **0 est le défaut** : c'est un échange, pas une amélioration. 20 à 40 restent discrets ; au-delà, ou avec un grand champ de vision, les bords peuvent devenir noirs parce que la caméra n'a pas filmé plus loin.

#### Régler la vue à la manette

Tout se règle en **maintenant R2**, sans rien ouvrir : l'image change pendant que tu règles, ce qui est le seul moyen de juger.

| R2 maintenu | Effet |
|---|---|
| **Stick gauche ↕** | Zoom |
| **Stick gauche ↔** | Convergence (proportionnelle) |
| **D-pad ←/→** | Convergence, pas à pas |
| **Clic stick gauche** | Remettre le zoom |
| **Clic stick droit** | Recentrer le regard |
| **Stick droit** | Regarder autour |

Tant que R2 est maintenu, les autres boutons ne font rien : la manette pilote la vue et rien d'autre. **Relâche R2** et les sticks font exactement ce qu'ils font sur un écran plat, en pleine lecture VR comme ailleurs : l'avance/recul fin, le volume et la vitesse de lecture, chacun là où ton réglage d'inversion des sticks les place. Au clavier, **Maj+V** remet d'un coup le regard et le zoom.

#### Dans un casque VR (Steam Frame)

Dans un casque, le mode côte à côte ne donne pas de relief : le casque affiche la page comme un écran plat flottant devant toi, et les deux images y arrivent l'une à côté de l'autre. Le bouton **XR** du lecteur fait l'inverse : la vidéo **prend tout le casque**, chaque œil reçoit son image, et tu regardes autour de toi **en tournant la tête**.

Le bouton n'apparaît que si le navigateur sait piloter un casque, **et** si Hoard est ouvert par une adresse en **https**. Sur une adresse en `http://` (une adresse IP du réseau local, par exemple), le navigateur refuse l'accès au casque et le bouton reste caché.

Le bouton se clique avec le **pointeur des manettes du casque** : pour des raisons de sécurité, les navigateurs n'ouvrent la vue immersive que sur un clic. Une fois dedans :

| Manettes du casque | Effet |
|---|---|
| **Gâchette** ou **A / X** | Lecture / pause |
| **Stick ←/→** | Recul / avance du seek moyen, 30 s par défaut, comme le D-pad de la manette (maintenu, ça répète) |
| **Clic stick** | Recentrer : là où tu regardes devient le centre du film |
| **B / Y** | Sortir de la vue immersive |

Le bouton système du casque en sort aussi. En sortant, tu retrouves le lecteur tel qu'il était, mode 180° compris. Fermer le lecteur ferme la vue immersive ; passer au fichier suivant ne la ferme pas.

La **convergence** du fichier s'applique aussi dans le casque. Le champ de vision, la vue élargie et l'image étirée ou non, en revanche, n'y servent à rien : c'est le casque qui connaît l'angle de ses écrans, donc la profondeur est juste d'office. Les messages du lecteur ne s'affichent pas dans le casque.

#### Reconnaissance et mémorisation

Un fichier VR se signale par un 🥽 dans la liste. Hoard le devine de deux façons : par le nom (les studios y mettent presque toujours `LR`, `3dh`, `180x180`, `VR180` ou `SBS`), et par la forme de l'image — deux yeux carrés côte à côte donnent exactement le double de large que de haut. Le nom se lit dès la liste ; la forme, seulement à l'ouverture du fichier.

Reconnaître un fichier **n'active pas** le mode : le bouton 🥽 se met simplement en évidence. Ouvrir un fichier pour vérifier quelque chose ne doit pas te projeter dans une vue de casque.

En revanche, **le mode que tu choisis est retenu pour ce fichier** et appliqué à sa réouverture, y compris depuis une autre machine — le choix fait sur le laptop vaut sur le Deck. Ça marche aussi dans l'autre sens : si Hoard se trompe et marque comme VR un fichier qui ne l'est pas, désactive le mode et il ne reviendra plus sur celui-là.

Enfin, le mode VR est refusé sur une vidéo lue en transcodage : redresser une image que le serveur est déjà en train de recalculer n'aurait pas de sens, et le NAS n'en a pas les moyens.

Les valeurs par défaut (champ de vision, vitesse du regard, image étirée ou non, convergence) se règlent dans **Paramètres → Player**.

> **Ce que votre machine doit pouvoir faire.** Ces fichiers sont souvent très définis (jusqu'à 8K) et encodés en HEVC. Hoard les envoie tels quels, sans les convertir : c'est l'appareil qui regarde qui doit savoir les décoder. Si l'image saccade ou refuse de s'ouvrir, c'est cette limite-là, et non le mode VR.

---

## Toute l'interface en côte à côte

Des lunettes XR en mode 3D coupent l'image en deux **en permanence**, pas seulement pendant une vidéo. Une interface dessinée une seule fois tombe donc à cheval sur la coupure : chaque œil n'en voit qu'une moitié. Et en sortir coûte une dizaine de secondes d'écran noir, parfois des réglages perdus.

Ce mode dessine **toute** l'application deux fois, une par œil : le code PIN, le navigateur, les visionneuses d'images et de PDF, la vidéo, les réglages et les dialogues. Les deux yeux voient **la même image** — ce n'est pas de la 3D, et c'est précisément ce qui la rend lisible et reposante.

### L'allumer et l'éteindre

| Comment | Geste |
|---|---|
| À la manette | **L1 + R1 + Select** — marche partout, y compris sur l'écran du code PIN |
| Au clavier | **Y** (ou **Alt+Y** si le curseur est dans un champ de saisie) |
| Au menu **Select** | ligne *🥽 Écran côte à côte* |
| Aux réglages | **Paramètres → Lunettes XR** |

**Le même geste l'éteint.** L'allumer par erreur sur un écran normal ne t'enferme donc pas dans un écran illisible.

### Un réglage par appareil

Contrairement à tout le reste, ce mode **ne suit pas d'une machine à l'autre** : il est enregistré dans le navigateur qui l'utilise. Le Deck avec les lunettes le garde allumé, le laptop et l'iPad ne le voient jamais. Il survit en revanche à un rechargement de la page, et il est en place avant même l'écran du code PIN.

### Avec une vidéo

Une **vidéo ordinaire** se voit des deux yeux avec **un seul téléchargement et un seul décodage** : l'œil droit reçoit une copie de l'image, pas une seconde lecture.

Une **vidéo 180°** garde tout son relief, et c'est la seule chose de l'écran qui ne soit pas identique dans les deux yeux — normal : ce fichier contient justement deux images différentes, une par œil, et cette différence *est* le relief. Mets le lecteur en **côte à côte** (touche **V**, ou le menu **Select**) et chaque moitié de l'écran reçoit l'œil qui lui revient, en entier.

Un réglage devient sans objet dans ce mode : **Image côte à côte étirée ou non** (touche **B**). Il sert à savoir si tes lunettes réétirent chaque demi-image ; ici chaque œil reçoit déjà une image entière, il n'y a rien à réétirer. La ligne disparaît du menu et la touche te le dit.

### Ce que ça coûte

Il y a deux fois plus d'interface à dessiner, donc la machine travaille davantage — mesuré sur un dossier de 2 000 fichiers, ce qui est un cas extrême. Déplacer le curseur y reste instantané ; changer de tri ou de dossier redessine la liste entière et prend à peu près deux fois le temps habituel. Sur un dossier de taille ordinaire, ça ne se voit pas.

---

## Gestes tactiles

Les gestes fonctionnent directement sur l'image vidéo.

> À la première ouverture d'une vidéo sur un appareil tactile, un court écran d'aide présente les principaux gestes. Touchez **Compris** pour le fermer ; il ne réapparaît plus ensuite.

### Tap simple

| Zone | Action |
|------|--------|
| Bande centrale étroite (haut) | Lecture / Pause |
| Bande étroite en bas-centre | Afficher / masquer les contrôles en plein écran |

### Double-tap

| Zone | Action |
|------|--------|
| Bord gauche (< 20 % de largeur) | Reculer de 30 s |
| Bord droit — tiers bas | Avancer de seek moyen (30 s par défaut) |
| Bord droit — tiers médian | Avancer de seek long (60 s par défaut) |
| Bord droit — tiers haut | Avancer de seek très long (120 s par défaut) |
| Centre | Plein écran |

### Triple-tap

Toggle entre les modes d'affichage **Fit** (image entière visible) et **Fill** (image recadrée).

### Swipe horizontal

Seek progressif dans la vidéo. La **vitesse dépend de la hauteur du doigt** : un swipe en haut de l'écran est plus rapide qu'en bas.

### Swipe vertical

| Zone horizontale | Action |
|-----------------|--------|
| Bord gauche (< 20 %) | Luminosité de l'image |
| Bord droit (> 80 %) | Volume |

---

## Raccourcis clavier

| Touche | Action |
|--------|--------|
| `↑ / ↓` *(sans média)* | Déplacer le curseur dans la liste |
| `↑ / ↓` *(média en cours)* | Volume +/− 10 % |
| `Entrée` | Ouvrir l'élément sous le curseur |
| `Espace` | Lecture / Pause |
| `← / →` | Seek court (10 s par défaut) |
| `Shift + ← / →` | Seek moyen (30 s par défaut) |
| `Ctrl + ← / →` | Seek long (60 s par défaut) |
| `Alt + ← / →` | Seek très long (120 s par défaut) |
| `F` | Plein écran (fenêtré dans le navigateur sur PC) |
| `Maj + F` | Vrai plein écran de l'OS (sur PC ; sinon `F11`) |
| `Échap` | Quitter le plein écran → fermer le player → remonter d'un cran dans l'arborescence |
| `M` | Muet / Son |
| `C` | Sous-titres (cycle des pistes / désactivé) |
| `[ / ]` | Vitesse − / + (0,5× → 1× → 1,5× → 2×) |
| `A` | Cycle aspect ratio (Fit / Fill / …) |
| `W` | Marquer vu / non vu |
| `PageDown / PageUp` | Vidéo suivante / précédente dans le dossier |
| `I / O` | Marquer point IN / OUT |
| `E` | Ouvrir la fenêtre Couper |
| `D` | Ouvrir la fenêtre Déplacer |
| `R` | Renommer (fichier en cours ou élément sélectionné) |
| `Suppr` | Supprimer le fichier en cours |
| `S` | Sauvegarder la position initiale du dossier |
| `?` | Afficher / masquer l'aide clavier |

---

## Manette / Gamepad

Hoard supporte les manettes de jeu via la **Gamepad API** du navigateur (Xbox, PlayStation DualSense, Switch Pro, Steam Deck, iPhone avec manette Bluetooth, etc.).

### Connexion

- Connecte la manette (USB ou Bluetooth) et appuie sur un bouton dans Hoard.
- Un toast « 🎮 Manette connectée » confirme la détection.
- **Steam Deck / Firefox** : Firefox n'envoie l'événement `gamepadconnected` qu'après un appui. Un toast « Appuyez sur un bouton pour activer la manette » apparaît si la manette est détectée mais pas encore active.

### Steam Frame

Ce qu'on sait après les premiers essais sur le casque (septembre 2026). Cette
section sera complétée.

- **Utilise Chromium, pas Firefox.** Sur le Frame, Firefox inverse les boutons
  **X** et **Y** : c'est un défaut connu de Firefox sous Linux avec la manette
  virtuelle de Steam, pas un défaut de Hoard. En plein écran, Firefox affiche
  aussi Hoard en petit dans un coin. Chromium n'a aucun de ces deux problèmes.
- **Plein écran de Chromium.** Hoard grandit avec l'écran : au-delà d'un
  affichage de 1920×1080, toute l'interface grossit en proportion de la place
  disponible, donc garde la même taille apparente quand le navigateur passe en
  plein écran. En dessous, rien ne change — laptop, iPad, Steam Deck, téléphone.
- **Lance le navigateur depuis Steam, en mode Gaming.** Ouvert depuis le mode
  bureau, le navigateur ne reçoit que la souris et Hoard ne voit aucune manette.
  Ajoute-le à Steam comme jeu non-Steam, puis lance-le depuis la bibliothèque
  (onglet **Non-Steam**).
- **Quelle manette.** Le **Steam Controller** fonctionne, les **manettes du
  Frame** aussi : deux manettes séparées, une par main, que le système présente
  comme une seule manette ordinaire. Le lecteur est disposé pour elles — la main
  gauche règle le volume, la vitesse et les sauts, la main droite le reste (voir
  le tableau plus bas).
- **HEVC (H.265) à confirmer.** Le Chromium du Frame ne lit peut-être pas le
  HEVC, alors que le Steam Deck le lit. Ouvre **Paramètres → Player → Tester les
  codecs** : la ligne « HEVC » dit si le navigateur sait le décoder. Le NAS ne
  transcode pas, donc un fichier que le navigateur ne décode pas ne se lira pas.
- **Clic droit en mode bureau** : clic sur le **stick droit**.
- **Vidéos 180° en relief** : le bouton **XR** du lecteur, voir
  [Dans un casque VR](#dans-un-casque-vr-steam-frame).
- **Une seule manette sous la main ?** Choisis le profil **Steam Frame, main droite seule**, décrit juste en dessous.

### Profils de manette

Hoard a deux profils, à choisir selon ce que tu as sous la main :

- **Standard (deux mains)** : une manette complète (Xbox, Steam Deck, les deux manettes du Frame). C'est tout ce que décrivent les tableaux plus bas.
- **Steam Frame, main droite seule** : seulement la manette droite du Frame, donc **A, B, X, Y, R1, R2, le stick droit et son clic (R3)**. Les commandes les plus utiles y sont regroupées.

Le profil se choisit dans **Paramètres → 🎮 Manette → Profil**, ou à la manette avec la ligne **🎮 Profil manette** du menu contextuel. Plus court encore : ouvre la carte des boutons (**Start**, ou la ligne **🎮 Aide manette** du menu dans le profil main droite) puis appuie sur **A** ; la carte passe à l'autre profil et se redessine, **B** la ferme. Ça marche dans les deux sens, avec une seule main. Le profil est propre à chaque appareil : passer le Frame en main droite ne change rien sur le Steam Deck.

Dans le profil **main droite seule**, la gâchette **R2** est la touche de combinaison (sauts, déplacer, supprimer) et **R1** le cadrage et la VR : à une main, la gâchette se tient plus facilement que la tranche. C'est l'inverse du profil Standard.

| | Liste de fichiers | Lecteur |
|---|---|---|
| **Stick ↕** | Déplacer le curseur | Volume |
| **Stick ↔** | — | Vitesse tant que le stick est tenu (comme le stick gauche du profil Standard) |
| **A** | Ouvrir | Lecture / Pause |
| **B** | Remonter d'un niveau | Fermer le lecteur |
| **Y** | Menu contextuel | Plein écran |
| **R3** (clic du stick) | — | Fit / Fill |
| **R2 + stick** | — | ← reculer de 30 s, → avancer de 30 s, ↑ avancer de 60 s, ↓ avancer de 15 s |
| **X** | Choix aléatoire | — |
| **R2 + X** | Déplacer l'entrée sélectionnée | Déplacer le fichier |
| **R2 + B** | Supprimer l'entrée sélectionnée | Supprimer le fichier |
| **R1 maintenu + stick** | — | Déplacer l'image zoomée ; en mode VR, regarder autour |
| **R1 + R2 + stick ↕** | — | Zoomer / dézoomer |
| **R1 + R3** | — | Revenir à 1× ; en mode VR, recentrer le regard |
| **R1 + R2 + R3** | — | En mode VR, remettre le zoom |

Dans toutes les fenêtres (menu, déplacer, supprimer, tags, paramètres, carte des boutons…), le **stick** remplace la croix : il choisit, **A** valide, **B** annule ou ferme. Tenu, il fait défiler comme la croix tenue.

Pour éviter de toucher le volume en réglant la vitesse, seul le sens où le stick est le plus poussé compte. Il n'y a pas d'avance fine dans ce profil : les sauts sous R2 et la vitesse jusqu'à 4× la remplacent. Le menu contextuel ne s'ouvre que depuis la liste, puisque Y fait le plein écran dans le lecteur. La carte des boutons (ligne **🎮 Aide manette** du menu) affiche ce profil quand il est actif.

### Actions — Lecteur vidéo

| Bouton | Base | + L1 | + R1 | + L1+R1 |
|--------|------|------|------|---------|
| **A** | Lecture / Pause | Sous-titres | Déplacer → Dossier 1 | Aller à 0% |
| **B** | Fermer le lecteur | — | Déplacer → Dossier 2 | Supprimer le fichier courant |
| **X** | Marquer vu / non vu | Ratio image | Déplacer → Dossier 3 | Déplacer le fichier courant |
| **Y** | Plein écran | Marquer point IN (segment) | Confirmer segment OUT | Ouvrir la fenêtre Exporter |
| **D-pad ←/→** | Seek moyen | Seek long | Seek très long | — |
| **D-pad ↑** | Avancer de 60 s (seek long) | Fichier précédent | Aller à 25% | — |
| **D-pad ↓** | Avancer de 15 s | Fichier suivant | Aller à 75% | Aller à 100% |
| **Select** | Menu contextuel | — | — | Écran côte à côte (lunettes XR) |
| **Start** | Afficher la carte des boutons | — | — | — |
| **L2** | Image côte à côte : auto / étirée / non (mode VR) | — | — | — |
| **R2** (maintenu) | Zoom dans l'image (voir ci-dessous) ; en mode VR, zoom, convergence, recentrage — voir plus haut | — | — | — |
| **L3** (clic stick) | Muet / Son | — | — | — |
| **R3** (clic stick) | — (libre) | — | — | — |
| **Stick gauche ↕** | Volume analogique | — | — | — |
| **Stick gauche ↔** | Vitesse de lecture tant que le stick est tenu : vers la gauche jusqu'à 0,25×, vers la droite jusqu'à 4× (2× sur une vidéo transcodée) ; au lâcher, retour à la vitesse d'avant | — | — | — |
| **Stick droit ↔** | Avance / recul fin (scrubbing) | — | — | — |

La main gauche règle ce que tu regardes — volume, vitesse, sauts dans la vidéo —, la main droite pilote le reste. C'est pensé pour les manettes du Steam Frame, une par main. L'option **Inverser les sticks** échange les deux sticks en entier, pour un gaucher. Une vitesse fixe reste disponible dans le **menu contextuel** (Select).

#### Zoomer dans la vidéo

Sur une vidéo ordinaire, **maintiens R2** pour zoomer sur une partie de l'image, comme dans PadView :

| R2 maintenu | Effet |
|---|---|
| **Stick gauche ↕** | Zoomer (vers le haut) ou dézoomer, jusqu'à 4× |
| **Stick droit** | Déplacer l'image zoomée : pousse vers ce que tu veux voir |
| **Clic stick gauche** | Revenir à 1× |

Tant que R2 est tenu, un encart en haut à gauche affiche le niveau de zoom et une petite carte de l'image, avec la partie à l'écran encadrée. On ne peut pas déplacer l'image au-delà de ses bords : les bandes noires ne servent à rien.

**Relâche R2** : le zoom reste en place, et les sticks reprennent le volume, la vitesse et l'avance. Le zoom repart à 1× quand tu changes de fichier ou que tu fermes le lecteur, et il ne s'applique pas en mode VR, qui a son propre zoom. Il fonctionne aussi en plein écran et quand toute l'interface est en côte à côte, où les deux yeux zooment ensemble.

### Actions — Navigateur de fichiers (sans vidéo)

| Bouton | Action |
|--------|--------|
| **D-pad ↑/↓** | Déplacer le curseur dans la liste |
| **Stick gauche Y** | Déplacer le curseur (analogique) |
| **A** | Ouvrir le fichier ou dossier sélectionné |
| **B** | Remonter d'un niveau |
| **X** | Choix aléatoire |
| **L1+X** | Marquer l'entrée sélectionnée vue / non vue |
| **Select** | Ouvrir le **menu contextuel** |
| **Start** | Afficher la carte des boutons |
| **L1+R1+B** | Supprimer l'entrée sélectionnée |
| **L1+R1+X** | Déplacer l'entrée sélectionnée |

### Menu contextuel (Select)

Tout ce que la barre de tri et les boutons de ligne proposent est accessible à la manette par un seul bouton : **Select** ouvre un menu qui liste ce qui s'applique là où tu te trouves. **D-pad** pour parcourir, **A** pour valider, **B** pour fermer.

Le menu comporte deux parties :

- **L'entrée sous le curseur** (si le curseur est posé) — Ouvrir, Marquer vu / non vu, Renommer, Tags, Accès rapide, Déplacer, Supprimer.
- **Le dossier courant** — les cinq critères de tri et le sens, les tags présents dans le dossier pour filtrer, Choix aléatoire, Nouveau dossier, Rafraîchir, Rechercher, Écran d'accueil, Téléchargements, Paramètres, Aide manette.

Ce qui ne s'applique pas à l'entrée n'est pas affiché : « Accès rapide » n'apparaît que sur un dossier, « Marquer vu » que sur un média ou une galerie.

**Select ouvre aussi le menu pendant la lecture**, avec le contenu du lecteur : ⏱ Départ du dossier, Marquer vu / non vu, Choix aléatoire, Sous-titres, Fit/Fill, Vitesse de lecture, Exporter les segments (s'il y en a), Renommer, Tags, Déplacer, Supprimer, Fermer le lecteur, Paramètres et Aide manette. C'est le seul chemin manette vers **⏱ Départ du dossier**, qui n'a pas de bouton dédié.

### Marquer vu / non vu sans ouvrir le fichier

Depuis la liste, **L1 + X** (profil Standard) ou l'entrée du menu bascule l'état d'un média sans le lire. C'est utile pour un film vu ailleurs, ou pour remettre à zéro une série qu'on veut reprendre.

Marquer **non vu** remet aussi la position de lecture à zéro — un fichier affiché comme non vu ne doit pas reprendre au milieu. Et rouvrir un fichier marqué vu pour le regarder le refait passer « en cours » : c'est la lecture réelle qui a le dernier mot.

### Modificateurs (L1 / R1)

Maintenir **L1** ou **R1** active une couche de commandes supplémentaires. Les deux ensemble (L1+R1) activent une quatrième couche. Un **badge en coin** (ex : « 🎮 L1 ») indique la couche active.

### Carte des boutons

Appuie sur **Start** (ou le bouton « Afficher la carte des boutons » dans Paramètres) pour afficher la liste de toutes les actions, groupée par couche — le lecteur, ses trois couches LB / RB / LB+RB, le browser et les sticks. Les durées d'avance et de recul y sont celles que tu as réglées, et les dossiers rapides y portent leurs vrais noms.

La liste se répartit en colonnes selon la largeur de l'écran : une seule sur téléphone, quatre sur un écran de bureau, six sur un affichage très large. **D-pad ↑/↓** fait défiler, **B** ou **Start** ferme.

### Fenêtres et manette

Toutes les fenêtres de Hoard (tags, renommage, nouveau dossier, sélecteur de dossier, file de téléchargements, écran de code PIN, écran de connexion) se pilotent à la manette : **D-pad** parcourt les champs et les boutons, **A** active celui qui est sélectionné, **B** ferme la fenêtre. Aucun écran ne demande de reprendre la souris.

### Paramètres manette

Dans **Paramètres → 🎮 Manette** :

| Paramètre | Description |
|-----------|-------------|
| **Manette activée** | Active / désactive complètement la détection gamepad |
| **Profil** | Standard (deux mains) ou Steam Frame, main droite seule — voir [Profils de manette](#profils-de-manette). Propre à cet appareil. |
| **Retour haptique** | Vibration courte sur play/pause, seek, vu/non vu (Chrome uniquement) |
| **Zone morte** | Seuil de détection des sticks (défaut 20%). Augmenter si les sticks dérivent. |

---

## Connexion

Quand Hoard est configuré avec un identifiant et un mot de passe (variables
`HOARD_AUTH_USER` / `HOARD_AUTH_PASS`, voir le guide d'installation), l'ouverture
affiche un **écran de connexion aux couleurs de Hoard** — plus la fenêtre grise du
navigateur, qui se pilotait mal à la manette sur le Steam Deck et le Steam Frame.

- **Une seule saisie.** La connexion est retenue **30 jours**, et le décompte
  repart dès que tu utilises Hoard : en usage régulier, tu ne ressaisis jamais
  rien. Chaque appareil a sa propre connexion.
- **À la manette** : le **D-pad** passe d'un champ à l'autre, **A** ouvre le
  clavier sur le champ sélectionné, puis **A** sur « Se connecter ».
- **Si la session expire** pendant que tu navigues, l'écran revient et tu
  reprends exactement où tu en étais — pas de page rechargée, pas de lecture
  perdue.
- **Tout déconnecter d'un coup** : définis la variable `HOARD_SECRET_KEY` et
  change sa valeur. Toutes les sessions, sur tous les appareils, cessent
  immédiatement d'être valables.

> **Le code PIN est autre chose.** Il verrouille l'écran d'une session déjà
> ouverte, sur ton propre appareil ; la connexion décide si le serveur te répond.
> Les deux restent indépendants.

> **`curl` continue de fonctionner** avec `-u identifiant:motdepasse`, comme
> avant — utile pour les scripts.

---

## FramePlayerX / HereSphere

Sur le **Steam Frame**, [FramePlayerX](https://github.com/remotesojourner/frameplayerx) lit les vidéos VR en natif, bien plus fluide que le navigateur.
Hoard parle sa langue (l'API HereSphere) : dans le casque, tu retrouves ce que Hoard sait de tes vidéos, et ce que tu regardes dans FramePlayerX remonte dans Hoard.

**Ajouter Hoard dans FramePlayerX** : *Sources › Add source › HereSphere*, puis :

- **URL** : l'adresse de Hoard suivie de `/heresphere`, par exemple `https://hoard.mondomaine.fr/heresphere`.
- **Identifiant et mot de passe** : le même compte que l'écran de connexion de Hoard (`HOARD_AUTH_USER` / `HOARD_AUTH_PASS`). Sans authentification configurée, laisse-les vides.

**Ce que tu vois dans le casque** :

- **En cours** : les vidéos commencées et pas encore vues.
- **Récemment vus** : les 50 dernières vidéos regardées, la plus récente en premier.
- **Non vus** : les vidéos jamais ouvertes de tes dossiers rapides, les plus récentes en premier.
- Puis **un groupe par dossier rapide**. Épingle dans Hoard les dossiers que tu veux voir dans le casque : FramePlayerX ne parcourt pas tout le NAS.

**Le format VR** suit ce que Hoard sait : le mode que tu as réglé pour le fichier dans le lecteur web (désactivé, 180° plat, 180° côte à côte), sinon le nom du fichier, sinon sa forme (une image deux fois plus large que haute = 180° côte à côte).

**Ta progression** : quand tu mets en pause, sautes dans la vidéo ou la fermes, FramePlayerX envoie la position à Hoard. La vidéo apparaît « en cours » dans Hoard, et passe « vue » au-delà du seuil réglé dans les Paramètres (90 % par défaut).
Dans l'autre sens, FramePlayerX garde sa propre position de reprise : il ne reprend pas là où tu t'es arrêté sur un autre appareil.

Déplacer, supprimer ou renommer reste dans l'interface web de Hoard.

### Parcourir dans Hoard, lire dans FramePlayerX ou VideoFrameVR

L'inverse est possible aussi : tu parcours tes dossiers dans Hoard, dans le navigateur du casque, et quand tu ouvres une vidéo, **elle se lit dans le lecteur du casque**, à l'endroit où tu t'étais arrêté.
Deux lecteurs sont possibles : FramePlayerX ou [VideoFrameVR](https://github.com/seaweeduk/VideoFrameVR).
Quand tu fermes la vidéo dans le lecteur, Hoard l'apprend, enregistre la position et revient à la liste, curseur sur la vidéo.
Dans la suite, « FramePlayerX » vaut aussi pour VideoFrameVR : Hoard affiche le nom du lecteur choisi.

**1. Régler le casque** (une fois, depuis n'importe quel appareil) : *Paramètres › 🥽 Lecteur du casque*.

- **Casque** : le nom du casque sur ton réseau local, ou son adresse IP. Par exemple `steam-frame.lan`. Tu le trouves dans la liste des appareils connectés de ta box ou de ton routeur. Hoard refuse une adresse qui n'est pas sur le réseau local.
  **Si ton NAS ne connaît pas les noms du réseau local** (`.lan`, `.local`), ce qui arrive quand il interroge un DNS public : mets l'**adresse IP** du casque, par exemple `192.168.1.30`, et réserve-la dans le DHCP de ta box ou de ton routeur pour qu'elle ne change pas.
  À l'enregistrement, Hoard essaie le nom depuis le serveur et te prévient s'il ne le trouve pas (« le serveur ne résout pas … ») ; le réglage est enregistré quand même.
- **Identifiant Steam de FramePlayerX** : le nombre qui permet à Hoard de mettre FramePlayerX au premier plan. Par exemple `5302428712275279872`.
  Pour le retrouver ailleurs : dans Steam (mode bureau), clic droit sur FramePlayerX › *Gérer › Ajouter un raccourci sur le bureau*, puis ouvre le raccourci créé : le nombre est après `steam://rungameid/` (méthode pas encore essayée sur le Frame).
  À défaut, il se calcule depuis l'AppId du raccourci non-Steam : AppId × 4294967296 + 33554432 (pour l'AppId `1234567890`, ça donne `5302428712275279872`).
  Sans identifiant, la lecture part quand même dans FramePlayerX, mais c'est à toi de le lancer ou de passer dessus : Hoard l'attend 20 secondes.
- **Lecteur** : *FramePlayerX* (par défaut) ou *VideoFrameVR (DeoVR)*. Choisis celui que tu utilises : les deux se pilotent de la même façon, mais ne préviennent pas de la même façon qu'une vidéo est fermée, et Hoard doit savoir lequel écoute.
- **Identifiant Steam de VideoFrameVR** (affiché quand VideoFrameVR est choisi) : le même genre de nombre, pour lancer VideoFrameVR. Son installeur l'ajoute à Steam comme raccourci non-Steam, dont le numéro dépend de ton compte : il n'y a pas de numéro commun à tous. Retrouve-le comme pour FramePlayerX (raccourci sur le bureau, nombre après `steam://rungameid/`). Sans lui, lance VideoFrameVR toi-même : Hoard l'attend 20 secondes et te le rappelle à l'écran.
- **Enregistrer**.

**2. Activer la bascule dans le casque**, et seulement là : *Paramètres › 🥽 Lecteur du casque › Lire dans le lecteur du casque*, ou à la manette, menu (**Select**) › **🥽 Lire dans FramePlayerX** (ou **VideoFrameVR**).
Ce réglage reste sur l'appareil où tu le prends : sur le PC ou le Deck, les vidéos continuent de se lire dans Hoard.

**À l'usage** :

- Ouvre une vidéo comme d'habitude (clic, Entrée, **A**). Hoard affiche « Lecture dans FramePlayerX » avec le titre et la position, qui avance.
- **Si FramePlayerX tourne déjà**, Hoard lui envoie la vidéo sans le relancer (Steam refuserait : « déjà lancé »), mais FramePlayerX reste derrière le navigateur. L'écran le rappelle : passe dessus toi-même, bouton Steam › FramePlayerX › « Reprendre le jeu ». S'il ne tourne pas, Hoard le lance et le met au premier plan.
- **↩ Reprendre ici** (ou **B**) : Hoard arrête de suivre la lecture et revient à la liste, sans toucher à FramePlayerX.
- Pour une seule vidéo, le menu (**Select**) propose l'autre façon : **▶ Lire ici** quand la bascule est active, **🥽 Lire dans FramePlayerX** quand elle ne l'est pas.
- Hoard enregistre la position toutes les 10 secondes, à la pause et à la fermeture ; la vidéo passe « vue » au-delà du seuil des Paramètres.
- Si la lecture ne peut pas partir, l'écran « Lecture dans FramePlayerX » devient « FramePlayerX n'a pas démarré la lecture » avec la raison, et il reste affiché jusqu'à ce que tu reviennes : nom du casque introuvable depuis le serveur (« … ne se résout pas » : mets son adresse IP), casque éteint ou FramePlayerX toujours pas prêt 20 secondes après son lancement (« FramePlayerX injoignable sur … »). **↩ Retour** (ou **B**) ramène à la liste, qui n'a pas changé. La même raison est écrite dans le journal du serveur.

Le retour automatique dans le navigateur quand tu quittes FramePlayerX dépend du casque : à vérifier lors du premier essai.

---

## Stash

[Stash](https://stashapp.cc) décrit une collection de vidéos : vignettes, performers, studio, tags, note, markers.
Hoard reste l'endroit où tu tries et où tu regardes ; Stash garde et décrit les vidéos que tu as décidé de garder.

### Le circuit : garder, garder pour éditer, identifier, éditer

Tu tries tes téléchargements dans Hoard avec tes dossiers rapides, comme avant :

| Décision | Geste dans Hoard | Destination |
|---|---|---|
| Pas bien | 🗑 Supprimer | — |
| Bien, on garde | Dossier rapide | `[[_keep` (le dossier de Stash), tag « Identify » |
| Bien, mais à éditer | **✂ Garder pour éditer** (dans la liste des dossiers rapides) | `[[_keep`, tags « Identify » et « Edit » |
| Pas sûr | Dossier rapide | `[[_review` |
| Édition faite | « Exporter les segments » | `[[_keep` (proposé par défaut) |

Il n'y a pas de bouton « Envoyer à Stash » : **tout ce qui arrive dans le dossier de Stash par Hoard est déclaré à Stash**, quel que soit le geste (dossier rapide, ↗ Déplacer, renommage, export des segments).
Un dossier entier déplacé dans `[[_keep` déclare chaque vidéo qu'il contient.
`[[_review` et le reste ne concernent pas Stash.

La vidéo **entière** entre dans Stash, même quand tu veux l'éditer : c'est elle que Stash sait identifier (une coupe n'a plus son empreinte).
Deux tags disent où elle en est :

| Tags dans Stash | Sens |
|---|---|
| Identify | Gardée, fiche pas encore vérifiée |
| Identify + Edit | À éditer, fiche pas encore vérifiée |
| Edit | Fiche vérifiée, prête à éditer |
| aucun | Gardée, vérifiée, terminée |

- **« Identify » n'est jamais retiré par Hoard**, même quand l'identification automatique a trouvé : une identification peut se tromper. Tu le retires toi-même dans Stash après avoir vérifié la fiche ; la liste « Identify » de Stash est ta file de vérification.
- **Hoard gère ces deux tags lui-même** : ils n'apparaissent jamais comme des tags ordinaires (barre de filtrage, lignes de la liste, fenêtre Tags, suggestions). Ils restent de vrais tags dans Stash.
- Dans la barre de filtrage de `[[_keep`, deux **filtres spéciaux** viennent en premier, avec un bord en pointillés : **« ✂ À éditer »** et **« 🔍 À identifier »**. Les vrais tags de Stash suivent.
- **« ✂ À éditer »** ne montre que les vidéos taguées « Edit ». La case **« Masquer les non identifiées »** (cochée par défaut) cache celles qui ont encore « Identify » : tu édites ce que tu as déjà vérifié.
- **« 🔍 À identifier »** montre les vidéos taguées « Identify » : ta file de vérification, sans quitter Hoard.
- Un seul filtre spécial à la fois ; chacun se combine avec un filtre de tag ordinaire. À la manette, ces lignes sont dans le menu, section « À éditer ».
- Dans la fenêtre **🏷 Tags**, deux interrupteurs en tête, **« 🔍 À identifier »** et **« ✂ À éditer »**, posent ou retirent ces tags dans Stash (✓ = posé). À la manette, on les atteint comme les autres boutons de la fenêtre.
- Les noms des deux tags se règlent dans *Paramètres › Stash* ; Hoard les crée dans Stash s'ils n'existent pas.

`[[_edit` ne sert plus à ce circuit : ses vidéos passent par « Garder pour éditer » au fil de l'eau.

### Éditer : exporter les segments vers Stash

Quand Stash est réglé, « Exporter les segments » propose le dossier de Stash comme destination (tu peux en choisir un autre).

- **La coupe hérite de la fiche de sa source** : titre, date, studio, performers, tags, URL, détails et note. Sans « Edit » (elle est éditée) ; avec « Identify » seulement si la source l'avait encore. En export individuel, chaque segment hérite de la même façon. Une source sans fiche Stash donne une arrivée normale (« Identify » seul).
- **L'original part dans `[[_edited`** (le dossier `[[_edited` à côté de `[[_keep`, réglable dans *Paramètres › Stash*). Hoard crée le dossier s'il manque. S'il était dans `[[_keep`, Stash oublie sa fiche sans toucher au fichier : la coupe a déjà repris ce qu'elle disait. Rien n'est supprimé : vider `[[_edited` reste à toi.
- **« Garder l'original à sa place »** (décochée par défaut) : cochée, l'original ne bouge pas.
- Si un fichier du même nom est déjà dans `[[_edited`, rien n'est écrasé : l'original reste où il est, et la carte du travail le dit.
- Si Stash ne répond pas, l'export est refusé avant de commencer : rien n'est écrit, rien ne bouge.

Sans Stash réglé, l'export garde son comportement d'avant : l'original suit la coupe dans le dossier de destination, sauf si tu coches la case.

### Ce que fait Hoard quand une vidéo arrive dans le dossier de Stash

1. Le déplacement se termine comme d'habitude : ton geste n'attend pas Stash.
2. Ensuite, en arrière-plan, Hoard demande à Stash de scanner la vidéo (vignette, aperçu, vignettes de la barre de lecture).
3. Il recopie ta position de lecture dans Stash, et ajoute une lecture si la vidéo est vue.
4. Il pose le tag « Identify » (et « Edit » pour « Garder pour éditer »).
5. Si tu l'as activé, il lance l'identification de Stash sur la vidéo ; quand elle est finie, la liste affiche ce qu'elle a trouvé (titre, studio, performers).

Si Stash ne répond pas, la vidéo reste dans `[[_keep` et Hoard l'écrit dans son journal (lignes `stash:`) ; le prochain scan de Stash la prendra.
Une vidéo posée dans `[[_keep` par un autre logiciel n'est pas vue par Hoard : c'est le scan normal de Stash qui la prend.

### Ce que tu vois dans Hoard

Pour les vidéos du dossier de Stash seulement :

- **Dans la liste** : la vignette de Stash, le titre de Stash à la place du nom de fichier (le nom de fichier reste en petit dessous), et une ligne avec la note (★ sur 5), le studio et les performers. Le tri par nom suit le titre affiché ; la recherche porte toujours sur les noms de fichiers.
- **Dans le lecteur** : au survol de la barre de lecture, une vignette de l'instant visé ; les markers de Stash sont des traits sur la barre (leur nom s'affiche au survol).
- **Dans FramePlayerX** (HereSphere) : la vignette et l'aperçu de Stash, les performers, le studio et les tags, les markers comme chapitres, la note, et le script (funscript) quand la vidéo en a un.

Ta progression reste dans Hoard, qui la recopie dans Stash : au plus toutes les 30 secondes pendant la lecture, et tout de suite à la pause et à la fermeture, que tu regardes dans Hoard, dans FramePlayerX ou par la bascule FramePlayerX.
Quand la vidéo passe « vue », Hoard ajoute une lecture dans Stash.

### Tags et note dans Stash

Pour les vidéos du dossier de Stash, **les tags et la note sont ceux de Stash** : tu les gères depuis Hoard, ils sont écrits dans Stash.

- **🏷 Tags** (bouton de la ligne, ou menu de la manette dans la liste et dans le lecteur) ouvre « Tags dans Stash » : les tags de la vidéo dans Stash, à ajouter ou retirer.
- Les **suggestions** sont les tags qui existent déjà dans Stash, les plus utilisés d'abord, filtrés par ce que tu tapes.
- Un tag que Stash n'a pas encore est **créé** dans Stash. Hoard garde la casse (`POV` reste `POV`) et ne crée jamais un doublon : taper `pov` ajoute le `POV` existant.
- La **barre de filtrage par tag** de la liste porte, dans ce dossier, les tags de Stash, après les deux filtres spéciaux « ✂ À éditer » et « 🔍 À identifier ».
- Les tags « Identify » et « Edit » ne sont ni listés parmi les tags ordinaires ni suggérés : les deux interrupteurs de la fenêtre s'en chargent (voir plus haut).
- **La note** : des étoiles de 1 à 5, en bas de la fenêtre Tags, ou **★ Note** dans le menu de la manette. ✕ (ou « Effacer la note ») l'efface. La note de la liste se met à jour tout de suite.

Les performers et le studio se gèrent dans Stash.
Une vidéo que Stash n'a pas encore scannée n'a pas de fiche : la fenêtre le dit, et rien n'est écrit.
Si Stash ne répond pas, Hoard affiche l'erreur et n'écrit rien nulle part.
Ailleurs que dans le dossier de Stash, les tags restent ceux de Hoard, comme avant.

### Déplacer et supprimer dans le dossier de Stash

Dans `[[_keep`, Hoard passe par Stash, pour que Stash ne perde rien de ce qu'il sait :

- **Déplacer ou renommer une vidéo** sans sortir du dossier : Stash déplace le fichier et garde sa fiche. Un sous-dossier déplacé est rescanné, et Stash reconnaît ses vidéos.
- **Supprimer** : Stash supprime la vidéo, sa fiche et ce qu'il avait généré.
- **Sortir une vidéo** du dossier (la renvoyer vers `[[_edit`, par exemple) : le fichier part comme d'habitude, et Hoard demande à Stash d'oublier la fiche, sans toucher au fichier.

Si Stash ne répond pas, Hoard refuse avec un message clair et rien ne bouge.
Le dossier de Stash lui-même ne peut être ni supprimé, ni renommé, ni déplacé depuis Hoard.

### Régler Stash

1. Dans Stash, *Settings › Security*, crée une clé d'API.
2. Dans Stash, *Settings › Library*, n'indexe **que** le dossier `[[_keep` : si Stash indexe tout `downloads`, il décrit aussi les vidéos pas encore triées.
3. Note le chemin sous lequel le conteneur Stash voit ce dossier (par exemple `/data/[[_keep`).
4. Dans Hoard, *Paramètres › Stash*, remplis :
   - **Adresse de Stash** : vue depuis le serveur Hoard, par exemple `http://192.168.1.10:9999`. Vide = fonction coupée, Hoard marche comme sans Stash.
   - **Clé d'API** : colle la clé. Le serveur la garde et ne la réaffiche jamais ; ✕ l'efface. Si tu changes l'adresse, retape la clé : Hoard ne l'envoie jamais à une autre adresse que celle avec laquelle tu l'as saisie.
   - **Dossier de Stash** : dans Hoard, `[[_keep` par défaut.
   - **Ce dossier vu par Stash** : le chemin noté à l'étape 3.
5. Clique **Tester** : Hoard affiche la version de Stash, ou l'erreur exacte (injoignable, clé refusée, adresse qui n'est pas Stash).
6. Enregistre.

**Identifier les vidéos à leur arrivée dans Stash** n'apparaît que quand Stash a une source d'identification (une stash-box, ou un scraper capable d'identifier une scène). Active-le pour que chaque vidéo gardée soit identifiée automatiquement.

## Dossiers rapides (épingles)

Les **dossiers rapides** permettent de déplacer un fichier vers un dossier fréquemment utilisé en deux taps.

- Clique sur l'icône 📌 à côté d'un dossier pour l'épingler / le désépingler.
- Les dossiers épinglés apparaissent dans le modal de déplacement.

---

## Téléchargement de vidéos

Hoard peut télécharger des vidéos depuis le web via **yt-dlp** et les sauvegarder directement sur le NAS.

### Installer la bookmarklet

1. Ouvre les **Paramètres** (bouton ⚙️ dans l'en-tête).
2. Descends jusqu'à la section **Téléchargements**.
3. **Glisse** le lien « 📥 Télécharger avec Hoard » vers ta barre de favoris.

> **Le lien contient un jeton d'accès personnel.** La bookmarklet s'exécute sur la
> page web de quelqu'un d'autre : ton navigateur n'y envoie jamais tes identifiants
> Hoard, et c'est ce jeton qui lui permet d'atteindre Hoard. Il autorise deux
> choses et rien d'autre : lancer un téléchargement, et en suivre l'avancement. Il
> ne permet ni de parcourir, ni de déplacer, ni de supprimer tes fichiers. Ne
> partage pas ce lien. Si ça t'arrive par erreur, utilise **🔑 Nouveau jeton** dans
> les paramètres : l'ancien lien cesse aussitôt de fonctionner, et tu réinstalles
> le favori en glissant le nouveau lien.

### Télécharger une vidéo

**Depuis n'importe quelle page web** — clique sur la bookmarklet. Elle soumet le téléchargement **en arrière-plan** et injecte une fenêtre de statut en direct directement dans la page courante — aucune navigation, aucun onglet ouvert. Le dialogue progresse à travers ⌛ « Analyse de l'URL… » → 📥 « Téléchargement… X% » → ✅ « Terminé ! » (fermeture automatique après 4 s). Si la file est occupée, il affiche ⏳ « En attente dans la file… — titre.mp4 » jusqu'à ce qu'un slot se libère. Tu peux annuler le job depuis le dialogue ou depuis le modal de file de téléchargement de Hoard.

> **Sites avec une CSP restrictive** : certains sites (souvent des sites de streaming chargés de publicités) bloquent, via leur `Content-Security-Policy`, les requêtes sortantes vers un domaine tiers comme celui de Hoard. Dans ce cas, la bookmarklet affiche ℹ️ « Hoard injoignable depuis cette page » et ouvre automatiquement Hoard dans un nouvel onglet pour y terminer le téléchargement.

> **« Hoard : accès refusé »** : le favori a été enregistré avant que le jeton ne
> soit régénéré. Ouvre les paramètres et glisse à nouveau le lien pour le remplacer.

> **Détection intelligente de la source vidéo** : la bookmarklet cherche la vidéo principale de la page — le plus grand `<video>` à l'écran, d'au moins 400×225 — et ignore les petites (aperçus de la barre de lecture, vignettes, pubs ou fenêtres de webcam). Si cette vidéo principale a une URL source directe, la bookmarklet l'envoie au lieu de l'URL de la page. Si elle est diffusée par le lecteur du site (une source `blob:`), elle envoie l'URL de la page, et yt-dlp extrait lui-même la vidéo. Elle y joint les playlists de flux que ce lecteur a chargées (`.m3u8` / `.mpd`) : quand yt-dlp ne sait pas lire la page, Hoard télécharge la première qui est une vidéo, jamais un direct (une webcam publicitaire est refusée avec un message clair). Quand cette playlist est une basse qualité nommée comme `…_240p.m3u8`, Hoard essaie d'abord les qualités supérieures et télécharge la meilleure disponible. **xHamster** fait exception : depuis la France, il demande une vérification d'âge que seul ton navigateur a passée, donc le serveur ne peut pas ouvrir la page. Sur xHamster (et ses miroirs), la bookmarklet lit l'adresse du flux dans la page elle-même et envoie celle-là, dans la meilleure qualité proposée. Pendant la pub qui précède la vidéo, il n'y a rien à envoyer : la bookmarklet affiche ❌ « Pub en cours ou vidéo pas encore lancée » ; relance-la une fois la vidéo en lecture. Cela permet de télécharger depuis des sites où yt-dlp n'a pas d'extracteur dédié (Patreon, lecteurs vidéo custom, embeds BunnyCDN, etc.). Le modal affiche un indicateur 🎬 quand une source directe a été détectée. L'URL de la page d'origine est automatiquement envoyée comme en-tête `Referer` pour que les CDN qui vérifient l'origine acceptent la requête.

**Depuis Hoard directement** — clique sur le bouton **📥** dans l'en-tête, colle l'URL et confirme.

**Indication de nom de fichier** : le champ « Nom du fichier » est pré-rempli avec le titre de la page lors de l'utilisation de la bookmarklet. Tu peux le modifier librement avant de lancer le téléchargement. S'il est laissé vide, yt-dlp extrait le titre automatiquement.

### File de téléchargement

Tous les téléchargements sont regroupés dans une file centrale accessible depuis le bouton **📥** dans l'en-tête :

- Un **badge** sur le bouton indique le nombre de téléchargements actifs.
  - Badge jaune = téléchargements en cours.
  - Badge vert = tous terminés (la file contient des éléments à supprimer).
- Clique sur le bouton pour ouvrir le **modal de file de téléchargement**, qui affiche chaque téléchargement avec son nom, sa barre de progression et son statut.
- Clique sur **✕** à côté d'un téléchargement terminé ou en erreur pour le retirer de la file.
- Clique sur **⏹** sur un téléchargement en attente ou en cours pour l'annuler immédiatement. Tout fichier `.part` partiel laissé par yt-dlp est effacé automatiquement.
- **File séquentielle** : les téléchargements s'exécutent un par un. Les nouveaux jobs attendent à l'état « pending » jusqu'à ce que le téléchargement en cours se termine, évitant la surcharge.
- **Les téléchargements continuent même si tu fermes l'onglet** : ils s'exécutent comme des threads en arrière-plan sur le NAS. Quand tu reviens sur Hoard, le widget de file se reconnecte automatiquement aux jobs en cours.
- **Rafraîchissement automatique** : quand un téléchargement se termine, le navigateur de fichiers se rafraîchit automatiquement si tu parcours le dossier de téléchargement.

### Historique des téléchargements

Le modal **📥** comporte deux parties :

- **En cours** — la file du moment (progression, annulation, retrait), qui disparaît une fois vidée.
- **Historique** — la liste **permanente** de tout ce qui a été téléchargé, conservée en base de données. Contrairement à la file, elle survit au redémarrage du NAS et n'expire pas.

Chaque ligne indique le nom du fichier, la date et le résultat :

| Statut | Signification |
|--------|---------------|
| ✓ Terminé | Le fichier est arrivé. Le bouton **Aller au fichier** ouvre son dossier et le met en évidence. |
| ✗ Échec | Le téléchargement a raté. Le message d'erreur est affiché sous la ligne. |
| ⊘ Annulé | Tu as arrêté le téléchargement. |
| ⚠ Interrompu (redémarrage) | Hoard s'est arrêté pendant le téléchargement. Le fichier n'est pas arrivé — il faut le relancer. |

Le bouton **Vider** efface l'historique (les fichiers déjà téléchargés ne sont pas touchés) ; **✕** retire une seule ligne.

Par défaut l'historique est conservé **sans limite** — c'est justement ce qui permet de retrouver un ajout ancien. Pour le borner : **Paramètres → Maintenance → Historique des téléchargements**, en nombre de jours (`0` = sans limite).

### Relancer un téléchargement

Chaque ligne de l'historique porte un bouton **↻**. Il remet la même vidéo en file d'attente, sans avoir à retrouver la page d'origine.

C'est utile pour les entrées **✗ Échec**, **⊘ Annulé** et **⚠ Interrompu** : le fichier n'est pas là, mais son adresse est conservée.

- Sur une entrée qui avait **réussi**, Hoard demande confirmation : la relance produit un **second** fichier à côté du premier, nommé `… (2)`.
- Hoard conserve la page d'origine du téléchargement et la retransmet, sans quoi beaucoup d'hébergeurs vidéo refuseraient la relance.
- En revanche, **les cookies de la session ne sont pas conservés** — ce sont des identifiants. Pour un site qui demande une connexion, c'est le fichier `cookies.txt` indiqué dans les réglages qui prend le relais.

### Où atterrissent les fichiers

Le modal 📥 affiche la destination sous deux formes : le nom relatif (ex. `Downloads`) et le **chemin complet** (ex. `/media/Downloads`). Si le dossier n'existe pas encore, la mention « sera créé » l'indique.

C'est important parce que le dossier de destination est **créé automatiquement** : une valeur de travers dans les réglages ne provoque aucune erreur, elle crée simplement un dossier ailleurs, où tous les téléchargements s'accumulent sans que rien ne le signale.

### Deux vidéos, deux fichiers

Quand la bookmarklet envoie le titre de la page comme nom de fichier, deux vidéos différentes d'un même site portent souvent le **même** titre. Hoard ajoute alors un suffixe — `Ma video.mp4`, puis `Ma video (2).mp4` — exactement comme un navigateur.

Sans cela, l'outil de téléchargement voyait un fichier du même nom, **sautait le téléchargement sans rien dire**, et la vidéo était perdue alors que l'interface affichait « Terminé ». Si le cas se présente malgré tout (téléchargement lancé sans nom de fichier), l'entrée passe désormais en **échec** avec un message qui explique quoi faire, jamais en « Terminé ».

### Paramètres

| Paramètre | Description |
|-----------|-------------|
| **Durées de seek** | Quatre niveaux configurables dans **Paramètres → Player** : court (défaut 10 s), moyen (30 s), long (60 s), très long (120 s). Utilisés par les boutons, les raccourcis clavier et les double-taps. |
| **Activer le transcodage** | Quand désactivé, Hoard envoie toujours le fichier original (`/api/file`) sans appeler le transcodeur. Utile si votre NAS est lent ou si votre navigateur lit nativement le format. |
| **Initial sweep par défaut** | Démarre les vidéos neuves à N secondes au lieu de 0. S'applique seulement si le fichier n'a aucune progression enregistrée. `0` le désactive globalement. |
| **Dossiers home** | Liste de dossiers nommés affichés sur l'écran d'accueil. Ajouter/supprimer dans **Paramètres → Dossiers home**. |
| **Dossier de téléchargement** | Dossier cible, relatif à la racine média (défaut : `Downloads`). Le **chemin complet** est affiché sous le champ, et un avertissement apparaît si le dossier n'existe pas encore — il sera créé au premier téléchargement. Le bouton **📂 Parcourir…** permet de le choisir par navigation plutôt qu'en le tapant. |
| **Chemin du fichier cookies** | Chemin absolu vers un fichier `cookies.txt` au format Netscape. Utile pour les sites qui nécessitent une authentification. |
| **Historique des téléchargements** | Nombre de jours conservés dans l'historique (**Paramètres → Maintenance**). `0` = sans limite (défaut). |

### À propos des cookies

La bookmarklet transmet le `document.cookie` de la page source. Attention : les **cookies HttpOnly ne sont pas accessibles en JavaScript** — pour les sites qui en ont besoin (ex : plateformes de streaming), exporte un fichier `cookies.txt` avec une extension navigateur et renseigne son chemin dans les paramètres.

---

## Maintenance

Section **Paramètres → Maintenance**, pour les opérations d'exploitation courantes.

### Journal

Hoard enregistre ses événements (téléchargements lancés, terminés, échoués, demandes de redémarrage) dans un fichier conservé **30 jours**, en plus des logs du conteneur. Le journal est consultable directement ici :

- Choix du nombre de lignes affichées (100 / 500 / 2000).
- Filtre par niveau : tous, info, avertissements, erreurs.
- **↻** actualise, **Copier** met le contenu dans le presse-papier (pratique pour le coller dans un ticket).

Les lignes sont en ordre chronologique, les plus récentes en bas.

### Redémarrer Hoard

Le bouton **↻ Redémarrer Hoard** relance l'application sans passer par Portainer ni le NAS. Utile quand un réglage bas niveau a changé, ou en cas de comportement anormal.

- Si un téléchargement est en cours, Hoard demande une confirmation supplémentaire : le redémarrage **interrompt définitivement** le téléchargement (il apparaîtra comme *Interrompu* dans l'historique).
- Une fois lancé, la page attend le retour du serveur et se recharge toute seule (jusqu'à 60 s). Au-delà, un message invite à vérifier le conteneur.
- Hoard ne se relance pas lui-même : c'est le conteneur qui le fait (`restart: unless-stopped` dans `docker-compose.yml`). En dehors d'un conteneur, le bouton **arrête** l'application — le message de confirmation le dit explicitement.

---

## Disposition responsive

| Écran | Mode |
|-------|------|
| Largeur > 700 px | Vue divisée : liste à gauche, player à droite |
| Largeur ≤ 700 px | Liste plein écran, player en overlay |

## Installer comme une app

Sur les navigateurs qui prennent en charge l'installation des web apps, Hoard peut maintenant s'installer comme une application autonome au lieu de rester dans un onglet classique. Sur iPad et iPhone, utilise l'action **Ajouter à l'écran d'accueil** du navigateur pour obtenir le même lancement en mode standalone.

Cette couche d'installation ne met en cache que le shell de l'application pour rouvrir l'interface plus vite. Hoard a toujours besoin d'une connexion active au NAS pour les appels API, la navigation dans les dossiers et la lecture vidéo.
